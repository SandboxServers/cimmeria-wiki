-- Module:ReviewMark (LR-53). Source: bundle/Module/ReviewMark.lua in the repository.
-- Shows whether the current revision of a page carries a review mark.
-- A mark is the JSON on Review:<page id> (see wikilib/review_mirror.py). It records one
-- human patrol of one exact revision. It is not a publishing gate and not a fact check.
-- The rev_id key and, when present, the page_id key are read here. The rev_sha256 key is
-- checked by the mirror, not here.
local p = {}

local REVIEWED_LABEL = 'Reviewed'
local UNREVIEWED_LABEL = 'Unreviewed AI draft'
local REVIEWED_NOTE = 'A human patrolled the text of this exact revision. '
	.. 'The mark ends at the next edit. It does not verify the facts and does not make the page official canon.'
local UNREVIEWED_NOTE = 'No human has patrolled this exact revision. '
	.. 'AI-assisted text is not official canon.'

-- Pure decision. mark is a decoded table or nil; currentRevId is a number or nil.
-- Returns true only when mark.rev_id is a whole number equal to currentRevId and, when the
-- mark carries page_id, page_id is a whole number equal to currentPageId.
function p.isReviewed(mark, currentRevId, currentPageId)
	if type(mark) ~= 'table' or type(currentRevId) ~= 'number' then
		return false
	end
	local rev = mark.rev_id
	if type(rev) ~= 'number' or rev % 1 ~= 0 then
		return false
	end
	local pid = mark.page_id
	if pid ~= nil then
		if type(pid) ~= 'number' or pid % 1 ~= 0 or pid ~= currentPageId then
			return false
		end
	end
	return rev == currentRevId
end

-- Decode mark text. Returns a table or nil for empty or invalid JSON.
function p.decode(text)
	if type(text) ~= 'string' or text == '' then
		return nil
	end
	local ok, value = pcall(mw.text.jsonDecode, text)
	if ok and type(value) == 'table' then
		return value
	end
	return nil
end

-- Pure rendering. Text always carries the state; the border is a second cue, never the only one.
function p.render(reviewed)
	local label = reviewed and REVIEWED_LABEL or UNREVIEWED_LABEL
	local note = reviewed and REVIEWED_NOTE or UNREVIEWED_NOTE
	local state = reviewed and 'reviewed' or 'unreviewed'
	local box = mw.html.create('div')
		:addClass('cimwiki-review')
		:addClass('cimwiki-review-' .. state)
		:attr('role', 'note')
		:css('border', '1px solid currentColor')
		:css('padding', '0.4em 0.8em')
		:css('margin', '0.5em 0')
		:css('max-width', '100%')
	box:tag('strong'):wikitext(label)
	box:wikitext(' ' .. note)
	return tostring(box)
end

function p.main(frame)
	local title = mw.title.getCurrentTitle()
	local reviewed = false
	if title and title.id and title.id > 0 then
		local markTitle = mw.title.makeTitle('Review', tostring(title.id))
		local text = markTitle and markTitle:getContent()
		reviewed = p.isReviewed(p.decode(text), title.latestRevisionId, title.id)
	end
	return p.render(reviewed)
end

return p
