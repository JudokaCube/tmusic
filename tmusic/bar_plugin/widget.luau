-- Player text and gestures are configured in tmusic's Desktop bars settings.
local connected = false
local function connect()
    if connected then return end
    connected = noctalia.runStream("tmusic bar --watch --json", function(line)
        local ok, data = pcall(noctalia.json.decode, line)
        if not ok or type(data) ~= "table" then return end
        barWidget.setText(data.plain or "tmusic")
        barWidget.setTooltip(data.plain_tooltip or "tmusic")
        barWidget.setColor(data.color or "primary")
        barWidget.setVisible(data.plain ~= "")
    end)
end
noctalia.setUpdateInterval(5000)
function update() connect() end
local function action(gesture)
    noctalia.runAsync({"tmusic", "bar-action", gesture})
end
function onClick() action("left") end
function onRightClick() action("right") end
function onMiddleClick() action("middle") end
function onScroll(axis, steps, startsGesture)
    if axis == "vertical" then
        action(steps < 0 and "scroll_up" or "scroll_down")
    end
end
barWidget.setText("tmusic")
connect()
