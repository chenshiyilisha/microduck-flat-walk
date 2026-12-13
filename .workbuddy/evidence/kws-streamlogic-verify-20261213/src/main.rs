//! MicroDuck KWS worker (aarch64, sherpa-onnx KeywordSpotter).
//!
//! TWO MODES:
//!   --wav <file>          : offline decode one WAV, print one JSON result (validate API chain)
//!   --device <ALSA dev>   : live capture loop, print one JSON per detected keyword
//!
//! SAFETY: this binary NEVER talks to robotd / sends intent / writes config / touches torque.
//! It only reads audio and prints keyword events to stdout. Wiring the event to any action
//! (e.g. wake-greet) is a SEPARATE, explicitly-authorized decision.
//!
//! Audio: dsnoop:CARD=aic3104,DEV=0 native format is S32_LE 2ch @16k; plughw converts.
//! We capture raw via `arecord` piped to stdout (S16_LE mono 16k) to avoid writing an
//! ALSA Rust binding; arecord does the S32->S16 + downmix. This keeps deps minimal.

use sherpa_onnx::{KeywordSpotter, KeywordSpotterConfig, Wave};
use std::env;
use std::process::{Command, Stdio};
use std::io::{BufReader, Read};

const SAMPLE_RATE: i32 = 16000;

struct Args {
    model_dir: String,
    keywords: String,
    wav: Option<String>,
    device: Option<String>,
    stream_file: Option<String>,
    threads: i32,
    score: f32,
    threshold: f32,
}

fn parse_args() -> Result<Args, String> {
    let a: Vec<String> = env::args().collect();
    let mut m = String::new();
    let mut k = String::new();
    let mut wav = None;
    let mut dev = None;
    let mut stream_file = None;
    let mut threads = 1;
    let mut score = 1.0f32;
    let mut threshold = 0.25f32;
    let mut i = 1;
    while i < a.len() {
        match a[i].as_str() {
            "--model" if i + 1 < a.len() => { m = a[i + 1].clone(); i += 2; }
            "--keywords" if i + 1 < a.len() => { k = a[i + 1].clone(); i += 2; }
            "--wav" if i + 1 < a.len() => { wav = Some(a[i + 1].clone()); i += 2; }
            "--device" if i + 1 < a.len() => { dev = Some(a[i + 1].clone()); i += 2; }
            "--stream-file" if i + 1 < a.len() => { stream_file = Some(a[i + 1].clone()); i += 2; }
            "--threads" if i + 1 < a.len() => { threads = a[i + 1].parse().unwrap_or(1); i += 2; }
            "--score" if i + 1 < a.len() => { score = a[i + 1].parse().unwrap_or(1.0); i += 2; }
            "--threshold" if i + 1 < a.len() => { threshold = a[i + 1].parse().unwrap_or(0.25); i += 2; }
            other => return Err(format!("unknown arg: {}", other)),
        }
    }
    if m.is_empty() || k.is_empty() {
        return Err("usage: md-kws-worker --model DIR --keywords FILE (--wav FILE | --device DEV) [opts]".into());
    }
    if wav.is_none() && dev.is_none() && stream_file.is_none() {
        return Err("need --wav or --device or --stream-file".into());
    }
    Ok(Args { model_dir: m, keywords: k, wav, device: dev, stream_file, threads, score, threshold })
}

fn make_spotter(a: &Args) -> Result<KeywordSpotter, String> {
    let dir = &a.model_dir;
    let mut cfg = KeywordSpotterConfig::default();
    cfg.model_config.transducer.encoder = Some(format!("{}/encoder-epoch-13-avg-2-chunk-16-left-64.int8.onnx", dir));
    cfg.model_config.transducer.decoder = Some(format!("{}/decoder-epoch-13-avg-2-chunk-16-left-64.onnx", dir));
    cfg.model_config.transducer.joiner = Some(format!("{}/joiner-epoch-13-avg-2-chunk-16-left-64.int8.onnx", dir));
    cfg.model_config.tokens = Some(format!("{}/tokens.txt", dir));
    cfg.model_config.num_threads = a.threads;
    cfg.keywords_file = Some(a.keywords.clone());
    cfg.keywords_score = a.score;
    cfg.keywords_threshold = a.threshold;
    KeywordSpotter::create(&cfg).ok_or_else(|| "KeywordSpotter::create failed (model/keywords load error)".into())
}

fn json_escape(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"").replace('\n', " ")
}

fn decode_samples(spotter: &KeywordSpotter, samples: &[f32], tag: &str) {
    let stream = spotter.create_stream();
    stream.accept_waveform(SAMPLE_RATE, samples);
    // 一手修正（2026-12-13）：sherpa 官方 rust example
    // rust-api-examples/examples/keyword_spotter.rs 在 accept_waveform 后追加 0.5s 静音
    // tail_padding 再 input_finished，并在 decode 循环内每步 get_result + 命中后 reset。
    // 旧实现无 tail padding 且 get_result 在循环外只调一次 → 官方真人 wav 全 KWS_NONE。
    let tail_padding = vec![0.0f32; (SAMPLE_RATE / 2) as usize];
    stream.accept_waveform(SAMPLE_RATE, &tail_padding);
    stream.input_finished();
    let mut detected = false;
    while spotter.is_ready(&stream) {
        spotter.decode(&stream);
        if let Some(r) = spotter.get_result(&stream) {
            if !r.keyword.is_empty() {
                detected = true;
                println!("{{\"event\":\"KWS_HIT\",\"keyword\":\"{}\",\"tokens\":\"{}\",\"tag\":\"{}\"}}",
                         json_escape(&r.keyword), json_escape(&r.tokens), json_escape(tag));
                spotter.reset(&stream);
            }
        }
    }
    if !detected {
        println!("{{\"event\":\"KWS_NONE\",\"tag\":\"{}\"}}", json_escape(tag));
    }
}

fn run_wav(a: &Args, spotter: &KeywordSpotter) -> Result<(), String> {
    let wav = a.wav.as_ref().unwrap();
    let wave = Wave::read(wav).ok_or_else(|| format!("read wav failed: {}", wav))?;
    if wave.sample_rate() != SAMPLE_RATE {
        return Err(format!("wav sample_rate {} != {}", wave.sample_rate(), SAMPLE_RATE));
    }
    decode_samples(spotter, wave.samples(), wav);
    Ok(())
}

/// Live capture: spawn `arecord -D DEV -f S32_LE -c 2 -r 16000`, read raw PCM
/// in 100 ms chunks, downmix stereo->mono + S32->f32, and feed ONE persistent
/// stream — exactly like sherpa-onnx official
/// `python-api-examples/keyword-spotter-from-microphone.py`.
///
/// WHY S32_LE 2ch: board capture matrix (2026-12-12) proved `dsnoop:CARD=aic3104,DEV=0`
/// only accepts its native S32_LE/2ch (S16/1ch combos all rc=1). `dsnoop` gives ALSA
/// multi-client reuse so KWS coexists with the existing mic worker; `plughw` would
/// also work with S32/2ch but would exclusively own the device. Both are supported
/// by using the hardware-native format and converting here.
///
/// 一手修正（2026-12-13，切帧漏检）：旧实现每 1s `create_stream()` 新建 stream，
/// 帧间无状态，多字唤醒词被 1s 边界切开后每段都不完整 → 拼不回来。本地对照
/// （kws-framing-loss-local-20261213.json）：整段喂入 zh_3 命中"文森特卡索/法国"、
/// zh_5 命中"周望军/落实"；切 1s 逐段新建 stream 则各只剩 1 词。官方实时示例
/// 明确：循环外 create_stream 一次、每 100ms chunk accept_waveform 到同一 stream、
/// while is_ready 内 decode/get_result、命中后 reset 同一 stream。照此实现。
fn run_live(a: &Args, spotter: &KeywordSpotter) -> Result<(), String> {
    let dev = a.device.as_ref().unwrap();
    let mut child = Command::new("arecord")
        .args(["-D", dev, "-f", "S32_LE", "-c", "2", "-r", "16000", "-q"])
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|e| format!("spawn arecord failed: {}", e))?;
    let stdout = child.stdout.take().ok_or("no arecord stdout")?;
    let mut reader = BufReader::new(stdout);

    // 官方实时写法：一个 stream 全程复用，绝不每帧新建。
    let chunk_ms = 100i32;
    let chunk_frames = ((SAMPLE_RATE as f64) * (chunk_ms as f64) / 1000.0) as usize;
    let chunk_bytes = chunk_frames * 2 * 4; // 2ch * S32(4B)
    let stream = spotter.create_stream();
    eprintln!(
        "KWS_LIVE_START device={} chunk={}ms stream=persistent fmt=S32_LE ch=2",
        dev, chunk_ms
    );
    loop {
        let mut buf = vec![0u8; chunk_bytes];
        let mut got = 0usize;
        while got < chunk_bytes {
            let n = reader.read(&mut buf[got..]).map_err(|e| format!("read: {}", e))?;
            if n == 0 { break; }
            got += n;
        }
        if got == 0 { break; }
        let samples: Vec<f32> = buf[..got]
            .chunks_exact(8) // 2ch * 4B
            .map(|c| {
                let l = i32::from_le_bytes([c[0], c[1], c[2], c[3]]);
                let r = i32::from_le_bytes([c[4], c[5], c[6], c[7]]);
                // downmix stereo -> mono, S32 -> f32 (avoid i32::MIN overflow)
                (((l as f64 + r as f64) / 2.0) / 2147483648.0) as f32
            })
            .collect();
        stream.accept_waveform(SAMPLE_RATE, &samples);
        while spotter.is_ready(&stream) {
            spotter.decode(&stream);
            if let Some(r) = spotter.get_result(&stream) {
                if !r.keyword.is_empty() {
                    println!(
                        "{{\"event\":\"KWS_HIT\",\"keyword\":\"{}\",\"tokens\":\"{}\",\"tag\":\"live\"}}",
                        json_escape(&r.keyword), json_escape(&r.tokens)
                    );
                    // 官方要求：命中后 reset 同一个 stream（不是新建）。
                    spotter.reset(&stream);
                }
            }
        }
    }
    let _ = child.kill();
    Ok(())
}

/// Offline verification of the live decode logic: read a WAV, feed it into ONE
/// persistent stream in 100ms chunks (identical to run_live's decode path),
/// decode in-loop, reset the SAME stream on hit. Proves the rolling logic
/// itself can spot multi-character keywords without the 1s-framing loss.
fn run_stream_file(a: &Args, spotter: &KeywordSpotter) -> Result<(), String> {
    let path = a.stream_file.as_ref().unwrap();
    let wave = Wave::read(path).ok_or_else(|| format!("read wav failed: {}", path))?;
    let sr = wave.sample_rate();
    let samples = wave.samples();
    let chunk = ((sr as f64) * 0.1) as usize; // 100ms
    let stream = spotter.create_stream();
    eprintln!("STREAM_FILE_START path={} rate={} chunk={}ms stream=persistent", path, sr, 100);
    let mut hits = 0;
    for c in samples.chunks(chunk) {
        stream.accept_waveform(sr, c);
        while spotter.is_ready(&stream) {
            spotter.decode(&stream);
            if let Some(r) = spotter.get_result(&stream) {
                if !r.keyword.is_empty() {
                    hits += 1;
                    println!("{{\"event\":\"KWS_HIT\",\"keyword\":\"{}\",\"tokens\":\"{}\",\"tag\":\"stream-file\"}}",
                             json_escape(&r.keyword), json_escape(&r.tokens));
                    spotter.reset(&stream);
                }
            }
        }
    }
    if hits == 0 {
        println!("{{\"event\":\"KWS_NONE\",\"tag\":\"stream-file\"}}");
    }
    Ok(())
}

fn main() {
    let a = match parse_args() {
        Ok(a) => a,
        Err(e) => { eprintln!("ERR {}", e); std::process::exit(2); }
    };
    let spotter = match make_spotter(&a) {
        Ok(s) => s,
        Err(e) => { eprintln!("{{\"event\":\"KWS_INIT_FAIL\",\"err\":\"{}\"}}", json_escape(&e)); std::process::exit(3); }
    };
    let res = if a.wav.is_some() {
        run_wav(&a, &spotter)
    } else if a.stream_file.is_some() {
        run_stream_file(&a, &spotter)
    } else {
        run_live(&a, &spotter)
    };
    if let Err(e) = res {
        eprintln!("{{\"event\":\"KWS_RUN_FAIL\",\"err\":\"{}\"}}", json_escape(&e));
        std::process::exit(4);
    }
}
