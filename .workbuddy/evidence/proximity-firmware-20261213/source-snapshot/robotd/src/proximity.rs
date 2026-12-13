//! ToF proximity decisions — the missing decision-layer consumer (`docs/ideas/autonomous_behavior.md`).
//!
//! Why this module exists: `tofd` broadcasts `tof.stream`, but before this module the only
//! in-daemon consumer was the theremin (an instrument, off by default). Nothing turned depth
//! into a *decision*. This module subscribes the same broadcast, applies freshness gating, and
//! reduces the nearest target (via `kinematics::hand::Tracker`, the same primitive the theremin
//! uses) to an obstacle / follow decision — reported on `robot.state.proximity` and, for the
//! nearest case, a sound tag.
//!
//! SAFETY (hard contract): this module NEVER writes a servo, NEVER sends a twist, NEVER touches
//! torque. It only reads depth and produces a value. Acting on the decision (head or legs) is a
//! separate, later stage guarded by explicit switches and the full physical gate — see
//! `Decision::head_follow_allowed` / `drive_allowed`, both of which require `physical_gate_open`.
//!
//! One-hand official semantics (checked 2026-12-13):
//! - `docs/ideas/autonomous_behavior.md:17` "ToF obstacle avoidance with freshness gating".
//! - `docs/ideas/autonomous_behavior.md:51` "Follow-the-leader — ToF handles the duck directly
//!   ahead" (BLE RSSI holds spacing; full following needs a second duck, so here it is a
//!   *decision* only, not a committed motion).
//! - Status bytes and the playable band are `kinematics::hand`'s decision, reused verbatim.
//!
//! Thresholds (`avoid_m`, `follow_m`) are ENGINEERING INITIAL VALUES, NOT first-hand constants:
//! they must be calibrated on the bench. `fresh_ms` mirrors theremin's FRAME_STALE.

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant};

use arc_swap::ArcSwapOption;
use duck_ipc_proto as proto;
use kinematics::hand::{self, Hand, Tracker};

/// How old a frame may be before the freshness gate closes. Mirrors `theremin::FRAME_STALE`.
pub const FRAME_STALE: Duration = Duration::from_millis(500);
const RECONNECT: Duration = Duration::from_secs(2);
const SUBSCRIBE_ID: u64 = 1;

/// Decision-layer configuration. `enabled` is off by default: this feature is opt-in.
#[derive(Debug, Clone, PartialEq)]
pub struct Config {
    /// Subscribe and publish decisions at all.
    pub enabled: bool,
    /// Nearest target closer than this is an obstacle. ENGINEERING INITIAL VALUE.
    pub avoid_m: f64,
    /// Target between avoid_m and follow_m is a follow candidate. ENGINEERING INITIAL VALUE.
    pub follow_m: f64,
    /// Minimum zones in the band for a confident target (mirrors hand::Config::default()).
    pub min_zones: usize,
    /// Play into which sound tag the nearest-case decision maps (pure software feedback).
    pub sound_on_avoid: bool,
}

impl Default for Config {
    fn default() -> Self {
        Self {
            enabled: false,
            avoid_m: 0.20,
            follow_m: 0.60,
            min_zones: 2,
            sound_on_avoid: true,
        }
    }
}

/// What the decision layer concluded this tick. Pure data; no servo/torque side effect.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Action {
    /// No fresh frame / no confident target — the freshness gate is closed (never fake-green).
    Hold,
    /// Nothing to decide: open space or target beyond the follow band.
    Idle,
    /// Something inside the avoid radius.
    Avoid,
    /// Something in the follow band.
    Follow,
}

impl Action {
    /// Stable wire label for `robot.state.proximity.action`.
    pub fn as_str(&self) -> &'static str {
        match self {
            Action::Hold => "hold",
            Action::Idle => "idle",
            Action::Avoid => "avoid",
            Action::Follow => "follow",
        }
    }
}

/// The decision snapshot published on `robot.state.proximity`.
#[derive(Debug, Clone, PartialEq)]
pub struct Decision {
    pub action: Action,
    /// Robust range to the target, metres. `None` when the freshness gate is closed.
    pub range_m: Option<f64>,
    /// How many zones backed the target (0 when gated off).
    pub zones: usize,
    /// Whether the target was held through a dropout rather than measured now.
    pub held: bool,
    /// True only when a *measured-now* frame was used (not a held memory).
    pub fresh: bool,
}

impl Default for Decision {
    fn default() -> Self {
        Self {
            action: Action::Hold,
            range_m: None,
            zones: 0,
            held: false,
            fresh: false,
        }
    }
}

/// Pure decision function — the Rust counterpart of `md_tof_proximity_decision.py::decide`.
/// No I/O, no clock, no hardware: fully unit-testable.
pub fn decide(hand: Option<Hand>, fresh: bool, cfg: &Config) -> Decision {
    if !fresh || hand.is_none() {
        return Decision::default();
    }
    let hand = hand.expect("checked above");
    if hand.zones < cfg.min_zones.max(1) || !hand.range_m.is_finite() || hand.range_m <= 0.0 {
        return Decision {
            action: Action::Hold,
            fresh: true,
            zones: hand.zones,
            ..Decision::default()
        };
    }
    let action = if hand.range_m < cfg.avoid_m {
        Action::Avoid
    } else if hand.range_m <= cfg.follow_m {
        Action::Follow
    } else {
        Action::Idle
    };
    Decision {
        action,
        range_m: Some(hand.range_m),
        zones: hand.zones,
        held: hand.held,
        fresh: !hand.held,
    }
}

/// State held by the reader thread and read by the control loop.
struct Frame {
    distance_mm: Vec<i16>,
    status: Vec<u8>,
    at: Instant,
}

/// A live depth consumer: one parked reader thread + a freshness-gated decision per tick.
pub struct Proximity {
    latest: Arc<ArcSwapOption<Frame>>,
    tracker: Tracker,
    socket: PathBuf,
}

impl Proximity {
    /// Build without starting the reader (used by tests — a reader pointed at an absent
    /// socket clears the slot and would race a test's injected frame).
    fn new(config: hand::Config, socket: PathBuf) -> Self {
        Self {
            latest: Arc::new(ArcSwapOption::empty()),
            tracker: Tracker::new(config),
            socket,
        }
    }

    /// Spawn the reader thread. One connection; reconnects with backoff.
    pub fn spawn(socket: PathBuf, hand_config: hand::Config) -> Self {
        let p = Self::new(hand_config, socket);
        let slot = p.latest.clone();
        let sock = p.socket.clone();
        let spawned = std::thread::Builder::new()
            .name("proximity-tof-reader".into())
            .spawn(move || read_frames(&sock, &slot));
        if spawned.is_err() {
            tracing::warn!("cannot spawn the proximity depth reader; no proximity decisions");
        }
        p
    }

    /// Whether depth frames are currently arriving (freshness-gated).
    pub fn has_frames(&self) -> bool {
        self.latest
            .load()
            .as_ref()
            .is_some_and(|f| f.at.elapsed() < FRAME_STALE)
    }

    /// One tick: freshness gate → track nearest target → decide. Never blocks.
    pub fn tick(&mut self, now: Instant, cfg: &Config) -> Decision {
        let frame = self.latest.load_full();
        let Some(frame) = frame.filter(|f| f.at.elapsed() < FRAME_STALE) else {
            return Decision::default();
        };
        let hand = self.tracker.track(&frame.distance_mm, &frame.status, now);
        decide(hand, true, cfg)
    }

    /// Test seam: push a frame directly (no reader thread).
    #[cfg(test)]
    fn push(&self, distance_mm: Vec<i16>, status: Vec<u8>) {
        self.latest.store(Some(Arc::new(Frame {
            distance_mm,
            status,
            at: Instant::now(),
        })));
    }
}

fn read_frames(socket: &Path, slot: &ArcSwapOption<Frame>) {
    loop {
        match stream_frames(socket, slot) {
            Ok(()) => tracing::warn!("proximity: depth stream ended"),
            Err(e) => tracing::warn!(error = %e, "proximity: depth stream"),
        }
        std::thread::sleep(RECONNECT);
    }
}

fn stream_frames(socket: &Path, slot: &ArcSwapOption<Frame>) -> Result<(), String> {
    use std::io::BufRead;
    use std::os::unix::net::UnixStream;

    let stream = UnixStream::connect(socket).map_err(|e| format!("connect: {e}"))?;
    let mut writer = stream.try_clone().map_err(|e| format!("clone: {e}"))?;
    use std::io::Write;
    let request = proto::Request::call(proto::Id::Number(SUBSCRIBE_ID), &proto::Call::TofStream);
    let line = serde_json::to_string(&request).map_err(|e| format!("encode: {e}"))?;
    writer
        .write_all(format!("{line}\n").as_bytes())
        .map_err(|e| format!("subscribe: {e}"))?;

    let mut reader = std::io::BufReader::new(stream);
    let mut buf = String::new();
    loop {
        buf.clear();
        match reader.read_line(&mut buf) {
            Err(e) => return Err(format!("read: {e}")),
            Ok(0) => return Err("tofd closed the stream".to_owned()),
            Ok(_) => {}
        }
        // The subscription answer names the sensor; subsequent notifications are frames.
        if let Ok(response) = serde_json::from_str::<proto::Response>(&buf)
            && let Ok(_status) = response.result_as::<proto::TofStreamResult>()
        {
            tracing::info!(sensor = ?_status.sensor, unavailable = ?_status.unavailable,
                hz = _status.hz, "proximity: subscribed to depth stream");
            continue;
        }
        let Some(wire) = serde_json::from_str::<proto::Request>(&buf)
            .ok()
            .and_then(|r| r.as_tof_frame())
        else {
            continue;
        };
        slot.store(Some(Arc::new(Frame {
            distance_mm: wire.distance_mm,
            status: wire.status,
            at: Instant::now(),
        })));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use kinematics::hand::Hand;

    fn cfg() -> Config {
        Config::default()
    }

    #[test]
    fn freshness_gate_never_fake_green() {
        let hand = Hand { range_m: 0.15, closeness: 0.9, zones: 8, held: false };
        assert_eq!(decide(Some(hand), false, &cfg()).action, Action::Hold);
        assert_eq!(decide(None, true, &cfg()).action, Action::Hold);
    }

    #[test]
    fn zone_thresholds() {
        let near = Hand { range_m: 0.15, closeness: 0.9, zones: 8, held: false };
        let mid = Hand { range_m: 0.40, closeness: 0.4, zones: 6, held: false };
        let far = Hand { range_m: 0.90, closeness: 0.0, zones: 4, held: false };
        assert_eq!(decide(Some(near), true, &cfg()).action, Action::Avoid);
        assert_eq!(decide(Some(mid), true, &cfg()).action, Action::Follow);
        assert_eq!(decide(Some(far), true, &cfg()).action, Action::Idle);
    }

    #[test]
    fn few_zones_held() {
        let few = Hand { range_m: 0.15, closeness: 0.9, zones: 1, held: false };
        assert_eq!(decide(Some(few), true, &cfg()).action, Action::Hold);
    }

    #[test]
    fn invalid_range_held() {
        let bad = Hand { range_m: -1.0, closeness: 0.0, zones: 8, held: false };
        assert_eq!(decide(Some(bad), true, &cfg()).action, Action::Hold);
    }

    #[test]
    fn held_frame_is_not_reported_fresh() {
        let held = Hand { range_m: 0.40, closeness: 0.4, zones: 6, held: true };
        let d = decide(Some(held), true, &cfg());
        assert_eq!(d.action, Action::Follow);
        assert!(!d.fresh);
        assert!(d.held);
    }

    #[test]
    fn tick_without_frames_holds() {
        let mut p = Proximity::new(hand::Config::default(), PathBuf::from("/nonexistent"));
        let d = p.tick(Instant::now(), &cfg());
        assert_eq!(d.action, Action::Hold);
        assert!(!p.has_frames());
    }

    #[test]
    fn config_default_is_off() {
        let c = Config::default();
        assert!(!c.enabled);
        assert!(c.avoid_m < c.follow_m);
    }
}
