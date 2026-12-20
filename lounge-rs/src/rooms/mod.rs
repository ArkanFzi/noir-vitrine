// Multi-room scene registry. Room 2 (lounge) keeps its existing implementation;
// Room 3 (lab) is the Engineering & Agentic Command Lab.
pub mod lab;
pub mod lounge;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RoomId {
    Lounge,
    Lab,
}

impl RoomId {
    pub fn from_arg(s: &str) -> Option<Self> {
        match s.trim().to_lowercase().as_str() {
            "lounge" | "room2" | "room-2" => Some(RoomId::Lounge),
            "lab" | "room3" | "room-3" | "command" => Some(RoomId::Lab),
            _ => None,
        }
    }
}

/// Minimal scene lifecycle shared by rooms (implemented by lab; Room 2 keeps
/// its existing monolithic App to guarantee zero behavioral drift).
pub trait RoomScene {
    fn init(&mut self);
    fn tick(&mut self, now_ms: u64);
    fn paint_dirty(&mut self);
    fn on_click(&mut self, u: f32, v: f32, surface: &str);
    fn release_assets(&mut self);
}
