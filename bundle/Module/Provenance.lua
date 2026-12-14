-- Module:Provenance (LR-52). Source: bundle/Module/Provenance.lua in the repository.
-- Renders the page status banner, the inline tier tag and the AI-assisted notice. Every state
-- carries visible text; no colour is used. Values are matched against the exact label text:
-- no aliases, no case folding, no trimming beyond MediaWiki's own parameter trimming.
-- A tracking category marks each unlabelled state; the category page is created by hand (D-52b).
local p = {}

local TRACKING_CATEGORY = 'Category:Pages with unlabelled provenance'

-- Source: docs/style/labels.md, "Page status labels" table (column 1). Copied, not derived.
local STATUS_LABELS = {
	'Historical SGW evidence',
	'Cimmeria reconstruction',
	'Current development',
	'Released and validated',
}

-- Source: docs/style/labels.md, "The five tiers" table (column 2). Copied, not derived.
local TIER_LABELS = {
	'2009 design',
	'Client data',
	'RE finding',
	'Emulator behaviour',
	'Seed data',
}

-- Owner-ruled wording (D-52a). The rendered text must equal these strings byte for byte.
local AI_NOTICE = 'AI-assisted page: drafted by an AI agent; not official canon.'
local AI_LORE_NOTICE = 'Community or agent synthesis: written by an AI agent; not official canon.'

local function toSet(list)
	local set = {}
	for _, label in ipairs(list) do
		set[label] = true
	end
	return set
end

local STATUS_SET = toSet(STATUS_LABELS)
local TIER_SET = toSet(TIER_LABELS)

-- Pure decisions. A value is valid only when it equals one listed label exactly.
function p.isStatus(s)
	return type(s) == 'string' and STATUS_SET[s] == true
end

function p.isTier(s)
	return type(s) == 'string' and TIER_SET[s] == true
end

-- Status calls seen on each page during one parse. Scribunto keeps module state for one parse.
local statusCalls = {}

local function countStatusCall()
	local key = mw.title.getCurrentTitle().prefixedText
	statusCalls[key] = (statusCalls[key] or 0) + 1
	return statusCalls[key]
end

-- Template arguments when called from Template:Provenance; the invoke arguments otherwise.
local function argsOf(frame)
	local parent = frame:getParent()
	return (parent and parent.args) or frame.args or {}
end

local function category()
	return '[[' .. TRACKING_CATEGORY .. ']]'
end

local function addDetail(box, name, value)
	if value ~= nil and value ~= '' then
		box:tag('div'):wikitext(name .. ': ' .. mw.text.nowiki(value))
	end
end

local function statusBox()
	return mw.html.create('div')
		:addClass('cimwiki-provenance')
		:addClass('cimwiki-provenance-status')
		:attr('role', 'note')
		:css('border', '1px solid currentColor')
		:css('padding', '0.4em 0.8em')
		:css('margin', '0.5em 0')
		:css('max-width', '100%')
		:css('overflow-wrap', 'anywhere')
end

local function unlabelledStatus()
	local box = statusBox()
	box:tag('strong'):wikitext('Page status: Unlabelled')
	return tostring(box) .. category()
end

local function moreThanOneStatus()
	local box = statusBox()
	box:tag('strong'):wikitext('More than one page status')
	return tostring(box) .. category()
end

local function validStatus(args)
	local box = statusBox()
	box:tag('strong'):wikitext('Page status: ')
	box:wikitext(args.status)
	if args.status == 'Current development' then
		addDetail(box, 'Commit', args.commit)
	elseif args.status == 'Released and validated' then
		addDetail(box, 'Tag', args.tag)
		addDetail(box, 'Evidence', args.evidence)
	end
	return tostring(box)
end

local function unlabelledTier()
	local span = mw.html.create('span')
		:addClass('cimwiki-provenance')
		:addClass('cimwiki-provenance-unlabelled')
		:wikitext('Unlabelled')
	return tostring(span) .. category()
end

-- Entry point for Template:Provenance. status and tier are not combined on one call.
function p.main(frame)
	local args = argsOf(frame)
	if args.status ~= nil and args.tier ~= nil then
		return unlabelledTier()
	end
	if args.status ~= nil then
		if countStatusCall() > 1 then
			return moreThanOneStatus()
		end
		if p.isStatus(args.status) then
			return validStatus(args)
		end
		return unlabelledStatus()
	end
	if args.tier ~= nil and p.isTier(args.tier) then
		local span = mw.html.create('span')
			:addClass('cimwiki-provenance')
			:addClass('cimwiki-provenance-tier')
			:wikitext('(' .. args.tier .. ')')
		return tostring(span)
	end
	return unlabelledTier()
end

-- Entry point for the status banner alone (LR-54p infobox and #invoke:Provenance|status).
-- A call without a status argument renders the Unlabelled banner and the tracking category.
function p.status(frame)
	if argsOf(frame).status == nil then
		return unlabelledStatus()
	end
	return p.main(frame)
end

-- Entry point for the inline tier tag alone (#invoke:Provenance|tier).
-- A call without a tier argument, or with a status argument, renders Unlabelled.
function p.tier(frame)
	local args = argsOf(frame)
	if args.tier == nil or args.status ~= nil then
		return unlabelledTier()
	end
	return p.main(frame)
end

-- Entry point for Template:AI-drafted. Only type=lore changes the wording.
function p.aiNotice(frame)
	local text = frame.args.type == 'lore' and AI_LORE_NOTICE or AI_NOTICE
	local box = mw.html.create('div')
		:addClass('cimwiki-provenance')
		:addClass('cimwiki-provenance-ai')
		:attr('role', 'note')
		:css('border', '1px solid currentColor')
		:css('padding', '0.4em 0.8em')
		:css('margin', '0.5em 0')
		:css('max-width', '100%')
		:css('overflow-wrap', 'anywhere')
	box:wikitext(text)
	return tostring(box)
end

return p
