local actions = require("./actions.luau")
local streamCommand = "tmusic bar --watch --json"
local connected = false
local lastUpdate = 0
local hovering = false
local current = {visible = false}

local function render()
    local mode = current.display or "icon"
    barWidget.setGlyph(mode == "text" and "" or (current.glyph or "music"))
    local showText = mode == "text" or mode == "both" or (mode == "hover" and hovering)
    barWidget.setText(showText and (current.plain or "") or "")
    barWidget.setTooltip(current.plain_tooltip or "tmusic · right-click for controls")
    barWidget.setColor(current.color or "primary")
    barWidget.setGlyphColor(current.color or "primary")
    barWidget.setVisible(current.connected == true and current.visible ~= false)
end

local function connect()
    if connected then return end
    connected = noctalia.runStream("while :; do " .. streamCommand .. "; sleep 2; done", function(line)
        local data = noctalia.json.decode(line)
        if type(data) ~= "table" then return end
        current = data
        lastUpdate = noctalia.nowMs()
        noctalia.state.set("player", data)
        render()
    end)
end
function update()
    connect()
    if lastUpdate > 0 and noctalia.nowMs() - lastUpdate > 6000 then
        barWidget.setVisible(false)
    end
end
function onHover(value) hovering = value; render() end
function onClick() actions.gesture("left", current) end
function onRightClick() actions.gesture("right", current) end
function onMiddleClick() actions.gesture("middle", current) end
function onScroll(axis, steps, startsGesture)
    if axis == "vertical" and steps ~= 0 then
        actions.gesture(steps < 0 and "scroll_up" or "scroll_down", current)
    end
end
noctalia.setUpdateInterval(2000)
render()
connect()
