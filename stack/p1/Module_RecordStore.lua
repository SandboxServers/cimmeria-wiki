-- Module:RecordStore (WB-16, P1 Bucket write isolation).
-- Synthetic test data only. Writes one row to the Bucket table ability_record from the
-- #invoke arguments. Results are observations, not launch gates.
--
-- Usage on a page: {{#invoke:RecordStore|put|id=1|name=Example|tier=1|cooldown=2.5}}
local p = {}

local BUCKET = 'ability_record'

local function toWhole(value)
    local n = tonumber(value)
    if n == nil or n ~= math.floor(n) then
        error('RecordStore: id and tier must be whole numbers', 3)
    end
    return n
end

function p.put(frame)
    local args = frame.args or {}
    local row = {
        id = toWhole(args.id),
        name = args.name or '',
        tier = toWhole(args.tier),
        cooldown = tonumber(args.cooldown) or 0,
    }
    mw.ext.bucket(BUCKET):put(row)
    return ''
end

return p
