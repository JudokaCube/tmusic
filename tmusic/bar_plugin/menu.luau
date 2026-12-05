local actions = require("./actions.luau")
local opened = false
local current = {}
local function render()
    local playing = current.alt == "playing"
    local connected = current.connected ~= false
    panel.render(ui.column({gap = 2, align = "stretch"}, {
        ui.label({text = current.title and current.title ~= "" and current.title or "tmusic", maxLines = 1, fontWeight = "bold"}),
        ui.label({text = current.artist or "", maxLines = 1, color = "on_surface_variant"}),
        ui.separator({}),
        ui.button({text = "Show tmusic", variant = "ghost", height = 30, onClick = "showPlayer"}),
        ui.button({text = playing and "Pause" or "Continue", variant = "ghost", height = 30, onClick = "toggle", enabled = connected}),
        ui.button({text = "Next song", variant = "ghost", height = 30, onClick = "nextSong", enabled = connected}),
        ui.button({text = "Previous song", variant = "ghost", height = 30, onClick = "previousSong", enabled = connected}),
        ui.button({text = "Restart song", variant = "ghost", height = 30, onClick = "restartSong", enabled = connected}),
        ui.button({text = "Stop", variant = "ghost", height = 30, onClick = "stop", enabled = connected}),
        ui.separator({}),
        ui.button({text = "Settings", variant = "ghost", height = 30, onClick = "settings"}),
        ui.button({text = "Quit tmusic", variant = "ghost", height = 30, onClick = "quit", enabled = connected}),
    }))
end
function onOpen(context)
    opened = true
    current = noctalia.state.get("player") or {connected = false}
    render()
end
function onClose() opened = false end
noctalia.state.watch("player", function(data)
    current = data or {}
    if opened then render() end
end)
local function act(action) panel.close(); actions.run(action) end
function showPlayer() act("show") end
function toggle() act(current.alt == "playing" and "pause" or "play") end
function nextSong() act("next") end
function previousSong() act("previous") end
function restartSong() act("restart") end
function stop() act("stop") end
function settings() act("settings") end
function quit() act("quit") end
