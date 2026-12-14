-- Module:Navbox (LR-54p, D-54b). A generic navigation frame: a title row and up to ten list rows,
-- each with an optional group label. The frame holds no page list of its own. Per-type navbox
-- instances (a page list in a template) are not part of this module.
-- Title rule: a missing or empty title renders the visible text 'Title missing' in the title row and
-- as the aria-label, so the frame is never unnamed and no value is silently dropped.
local p = {}

local ROWS = 10
local TITLE_MISSING = 'Title missing'

-- Template arguments when called from a template; the invoke arguments when called on a page.
-- Page-level #invoke with named arguments is probably unsupported: the frame may not carry them on a
-- page. This is pending contract test 10 (tests/contract/test_bundle_infobox.py), which records the
-- result. Do not rely on the page-level branch until test 10 says supported.
local function argsOf(frame)
	local parent = frame:getParent()
	if parent ~= nil then
		return parent.args
	end
	return frame.args
end

-- Entry point for Template:Navbox. The list values are wikitext (links); the title and group
-- labels are plain text and are escaped.
function p.main(frame)
	local args = argsOf(frame)
	local title = args.title
	if title == nil or title == '' then
		title = TITLE_MISSING
	end
	local box = mw.html.create('div')
		:addClass('cimwiki-navbox')
		:attr('role', 'navigation')
		:attr('aria-label', title)
		:css('border', '1px solid currentColor')
		:css('padding', '0.4em 0.8em')
		:css('margin', '0.5em 0')
		:css('max-width', '100%')
		:css('overflow-wrap', 'anywhere')
	box:tag('div'):addClass('cimwiki-navbox-title'):tag('strong'):wikitext(mw.text.nowiki(title))
	for i = 1, ROWS do
		local list = args['list' .. i]
		local group = args['group' .. i]
		local hasList = list ~= nil and list ~= ''
		local hasGroup = group ~= nil and group ~= ''
		if hasList or hasGroup then
			local row = box:tag('div'):addClass('cimwiki-navbox-row')
			if hasGroup then
				row:tag('div'):addClass('cimwiki-navbox-group'):wikitext(mw.text.nowiki(group))
			end
			if hasList then
				row:tag('div'):addClass('cimwiki-navbox-list'):wikitext(list)
			end
		end
	end
	return tostring(box)
end

return p
