local command = {"tmusic"}
local M = {}
function M.run(action)
    if action == "menu" then
        noctalia.togglePanel("tmusic/player:controls")
        return
    end
    local args = table.clone(command)
    table.insert(args, "bar-action")
    table.insert(args, action)
    noctalia.runAsync(args, function(result)
        if result.exitCode ~= 0 then
            noctalia.notifyError("tmusic", "Could not reach the player. Open tmusic and try again.")
        end
    end)
end
function M.gesture(gesture, data)
    local defaults = {left = "toggle", right = "menu", middle = "next", scroll_up = "volume_up", scroll_down = "volume_down"}
    M.run(data.actions and data.actions[gesture] or defaults[gesture])
end
return M
