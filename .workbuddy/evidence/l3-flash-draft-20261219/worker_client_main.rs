//! 【L3 落板源码草案 · FLASH_REQUIRED · 已交叉编译通过/仍未上板运行】
//! 编译验证 2026-12-19：WSL aarch64 产物 sha 9f32b60d…（BUILD_OK），x64 wav 零回归冒烟
//!   SMOKE_NONE_OK/NO_FALSE_WAKE；证据 .workbuddy/evidence/l3-worker-compile-verify-20261219.json。
//!   编译通过≠可出货：真板运行/真人命中/词表阈值/peer_cred/socket 落板/真发 intent 仍 UNVERIFIED。
//! MicroDuck KWS worker — 在已上板版本(kws-worker-src/src/main.rs, sha e425cae2…)基础上，
//! 只做一件事：给事件输出加一条**单向 AF_UNIX client 通道**（--socket）。
//!
//! 一手依据（2026-12-19）：
//! - 原 main.rs:7-9 SAFETY 契约 NEVER talks to robotd / no intent / no torque 保持不变；
//!   本草案只发「事件」，不发 intent、不读命令、不解析输入。
//! - 原 main.rs:97/104/178 的 println! 输出 {"event":"KWS_HIT"/"KWS_NONE",...} 一行一条；
//!   本草案把这些行原样改走 socket（--wav 模式保留 stdout）。
//! - framing 单换行 NDJSON：duck-ipc-proto lib.rs:10-13。
//! - 字段白名单 {event,keyword,tokens,tag,seq}：md_kws_transport_contract.py ALLOWED_FIELDS；
//!   seq 为可选 int>=0，仿 TofFrame.seq（tof/src/main.rs:55-58）使断线丢事件可见、不补发。
//! - 消费者 listener 0660/group=robot：configd main.rs:21/335-403、tof main.rs:607-628。
//!
//! 设计边界（不可越）：
//! - worker 是 client 只发不收：不 recv()、不解析任何命令 → 无法被事件体注入动作；
//! - 写失败断线重连：有限次快速重试后立即丢弃该事件并记 stderr，**绝不阻塞音频读取循环**
//!   （arecord 管道积压会导致漏检）；丢弃用 seq 缺口在消费者侧可见。
//! - 事件字段固定白名单，不接受外部注入 method/intent/params。
//!
//! 落地前必须：WSL 交叉编译(build_kws_worker.sh aarch64)验证 → 板上 sha 比对 → 独立拍板。
//! 真人命中 / 词表阈值 / socket 落板 / peer_cred 实测仍 UNVERIFIED；ship_verdict=NOT_SHIPPABLE。

use sherpa_onnx::{KeywordSpotter, KeywordSpotterConfig, Wave};
use std::env;
use std::io::{BufReader, Read, Write};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Duration;

const SAMPLE_RATE: i32 = 16000;
// 断线快速重试：低次数 + 短超时，避免阻塞 arecord 管道（一手依据见顶部设计边界）。
const SEND_RETRIES: u8 = 2;
const SEND_TIMEOUT_MS: u64 = 300;

struct Args {
    model_dir: String,
    keywords: String,
    wav: Option<String>,
    device: Option<String>,
    threads: i32,
    score: f32,
    threshold: f32,
    socket: Option<String>,   // NEW: 单向事件通道；None 时 --wav 走 stdout
}

fn parse_args() -> Result<Args, String> {
    let a: Vec<String> = env::args().collect();
    let mut m = String::new();
    let mut k = String::new();
    let mut wav = None;
    let mut dev = None;
    let mut threads = 1;
    let mut score = 1.0f32;
    let mut threshold = 0.25f32;
    let mut socket = None;
    let mut i = 1;
    while i < a.len() {
        match a[i].as_str() {
            "--model" if i + 1 < a.len() => { m = a[i + 1].clone(); i += 2; }
            "--keywords" if i + 1 < a.len() => { k = a[i + 1].clone(); i += 2; }
            "--wav" if i + 1 < a.len() => { wav = Some(a[i + 1].clone()); i += 2; }
            "--device" if i + 1 < a.len() => { dev = Some(a[i + 1].clone()); i += 2; }
            "--threads" if i + 1 < a.len() => { threads = a[i + 1].parse().unwrap_or(1); i += 2; }
            "--score" if i + 1 < a.len() => { score = a[i + 1].parse().unwrap_or(1.0); i += 2; }
            "--threshold" if i + 1 < a.len() => { threshold = a[i + 1].parse().unwrap_or(0.25); i += 2; }
            "--socket" if i + 1 < a.len() => { socket = Some(a[i + 1].clone()); i += 2; }
            other => return Err(format!("unknown arg: {}", other)),
        }
    }
    if m.is_empty() || k.is_empty() {
        return Err("usage: md-kws-worker --model DIR --keywords FILE (--wav FILE | --device DEV) [--socket PATH] [opts]".into());
    }
    if wav.is_none() && dev.is_none() {
        return Err("need --wav or --device".into());
    }
    Ok(Args { model_dir: m, keywords: k, wav, device: dev, threads, score, threshold, socket })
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

/// NEW: 单向事件输出。只发不收；写失败快速重试后丢弃，绝不阻塞音频循环。
struct EventSink {
    path: Option<String>,
    conn: Option<UnixStream>,
    seq: u64,
    stdout_mode: bool,
}

impl EventSink {
    fn new(socket: Option<String>, stdout_mode: bool) -> Self {
        EventSink { path: socket, conn: None, seq: 0, stdout_mode }
    }

    fn reconnect(&mut self) -> bool {
        let Some(path) = &self.path else { return false; };
        if !Path::new(path).exists() {
            return false; // 消费者未起来：不建 socket，事件丢弃靠 seq 缺口可见
        }
        match UnixStream::connect(path) {
            Ok(s) => {
                let _ = s.set_write_timeout(Some(Duration::from_millis(SEND_TIMEOUT_MS)));
                self.conn = Some(s);
                true
            }
            Err(_) => false,
        }
    }

    /// 只发事件行；字段固定白名单，不接受外部注入。
    fn emit(&mut self, line: String) {
        if self.stdout_mode {
            println!("{}", line);
            return;
        }
        if self.path.is_none() {
            return;
        }
        let bytes = format!("{}\n", line);
        for attempt in 0..=SEND_RETRIES {
            if self.conn.is_none() && !self.reconnect() {
                // 快速失败：不 sleep 等待消费者，避免阻塞 arecord 管道
                continue;
            }
            let ok = self.conn.as_mut()
                .and_then(|s| s.write_all(bytes.as_bytes()).ok())
                .is_some();
            if ok {
                return;
            }
            self.conn = None; // 断线：下次循环重连
            if attempt < SEND_RETRIES {
                std::thread::sleep(Duration::from_millis(SEND_TIMEOUT_MS));
            }
        }
        // 已达重试上限：丢弃该事件，记 stderr 诊断（seq 缺口消费者可见）
        eprintln!("KWS_EVENT_DROPPED seq={} (consumer unavailable)", self.seq);
    }

    fn next_hit(&mut self, keyword: &str, tokens: &str, tag: &str) -> String {
        let s = self.seq;
        self.seq = self.seq.saturating_add(1);
        format!("{{\"event\":\"KWS_HIT\",\"keyword\":\"{}\",\"tokens\":\"{}\",\"tag\":\"{}\",\"seq\":{}}}",
                json_escape(keyword), json_escape(tokens), json_escape(tag), s)
    }

    fn next_none(&mut self, tag: &str) -> String {
        let s = self.seq;
        self.seq = self.seq.saturating_add(1);
        format!("{{\"event\":\"KWS_NONE\",\"tag\":\"{}\",\"seq\":{}}}", json_escape(tag), s)
    }
}

fn decode_samples(spotter: &KeywordSpotter, sink: &mut EventSink, samples: &[f32], tag: &str) {
    let stream = spotter.create_stream();
    stream.accept_waveform(SAMPLE_RATE, samples);
    let tail_padding = vec![0.0f32; (SAMPLE_RATE / 2) as usize];
    stream.accept_waveform(SAMPLE_RATE, &tail_padding);
    stream.input_finished();
    let mut detected = false;
    while spotter.is_ready(&stream) {
        spotter.decode(&stream);
        if let Some(r) = spotter.get_result(&stream) {
            if !r.keyword.is_empty() {
                detected = true;
                let line = sink.next_hit(&r.keyword, &r.tokens, tag);
                sink.emit(line);
                spotter.reset(&stream);
            }
        }
    }
    if !detected {
        let line = sink.next_none(tag);
        sink.emit(line);
    }
}

fn run_wav(a: &Args, spotter: &KeywordSpotter, sink: &mut EventSink) -> Result<(), String> {
    let wav = a.wav.as_ref().unwrap();
    let wave = Wave::read(wav).ok_or_else(|| format!("read wav failed: {}", wav))?;
    if wave.sample_rate() != SAMPLE_RATE {
        return Err(format!("wav sample_rate {} != {}", wave.sample_rate(), SAMPLE_RATE));
    }
    decode_samples(spotter, sink, wave.samples(), wav);
    Ok(())
}

fn run_live(a: &Args, spotter: &KeywordSpotter, sink: &mut EventSink) -> Result<(), String> {
    let dev = a.device.as_ref().unwrap();
    let mut child = Command::new("arecord")
        .args(["-D", dev, "-f", "S32_LE", "-c", "2", "-r", "16000", "-q"])
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|e| format!("spawn arecord failed: {}", e))?;
    let stdout = child.stdout.take().ok_or("no arecord stdout")?;
    let mut reader = BufReader::new(stdout);
    let chunk_ms = 100i32;
    let chunk_frames = ((SAMPLE_RATE as f64) * (chunk_ms as f64) / 1000.0) as usize;
    let chunk_bytes = chunk_frames * 2 * 4;
    let stream = spotter.create_stream();
    eprintln!("KWS_LIVE_START device={} chunk={}ms stream=persistent fmt=S32_LE ch=2 socket={:?}",
              dev, chunk_ms, a.socket);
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
            .chunks_exact(8)
            .map(|c| {
                let l = i32::from_le_bytes([c[0], c[1], c[2], c[3]]);
                let r = i32::from_le_bytes([c[4], c[5], c[6], c[7]]);
                (((l as f64 + r as f64) / 2.0) / 2147483648.0) as f32
            })
            .collect();
        stream.accept_waveform(SAMPLE_RATE, &samples);
        while spotter.is_ready(&stream) {
            spotter.decode(&stream);
            if let Some(r) = spotter.get_result(&stream) {
                if !r.keyword.is_empty() {
                    let line = sink.next_hit(&r.keyword, &r.tokens, "live");
                    sink.emit(line);
                    spotter.reset(&stream);
                }
            }
        }
    }
    let _ = child.kill();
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
    // --wav 保留 stdout 模式（零回归）；live 模式有 --socket 则走 socket、否则 stdout。
    let stdout_mode = a.socket.is_none() || a.wav.is_some();
    let mut sink = EventSink::new(a.socket.clone(), stdout_mode);
    let res = if a.wav.is_some() { run_wav(&a, &spotter, &mut sink) }
              else { run_live(&a, &spotter, &mut sink) };
    if let Err(e) = res {
        eprintln!("{{\"event\":\"KWS_RUN_FAIL\",\"err\":\"{}\"}}", json_escape(&e));
        std::process::exit(4);
    }
}
