-- Module:TypeInfobox (LR-54p). Entry points for the pilot type infoboxes:
-- gameSystem (Template:Infobox/Game system) and policyAndHelp (Template:Infobox/Policy and help).
-- Layouts: docs/style/types/game-system.md section 5 and docs/style/types/policy-and-help.md section 5.
-- Label lists are not copied here. They come from Module:Provenance (LR-52); this module names only
-- the type subsets below. The infobox calls only isStatus and isTier from Module:Provenance. It never
-- calls main, status or tier, and it renders no status banner (the page's Provenance call does that).
-- Every problem carries visible text and adds the page to the tracking category (D-54a).
local Provenance = require('Module:Provenance')

local p = {}

local TRACKING_CATEGORY = 'Category:Pages with unlabelled provenance'

-- Parameter specs. tests/unit/test_bundle_infobox.py parses each entry line against the section 5
-- table of the matching layout, so keep one parameter per line in this form.
-- Game system: status values from game-system.md section 3; evidence values from section 4 (tiers).
local GAME_SYSTEM = {
	status = { required = true, values = { 'Cimmeria reconstruction', 'Current development' } },
	commit = { required = false, requiredWhen = 'Current development', format = 'hex40' },
	evidence = { required = false, values = { 'Emulator behaviour', 'Seed data' } },
}

-- Policy and help: status values from policy-and-help.md section 3; no evidence (section 5).
local POLICY_AND_HELP = {
	status = { required = true, values = { 'Current development' } },
	commit = { required = true, format = 'hex40' },
}

local function isListed(list, value)
	for _, item in ipairs(list) do
		if item == value then
			return true
		end
	end
	return false
end

local function isHex40(value)
	return #value == 40 and value:match('^[0-9a-f]+$') ~= nil
end

-- Pure check. Returns a list of problem strings; an empty list means valid.
local function check(spec, args)
	local problems = {}
	local unknown = {}
	for name in pairs(args) do
		if spec[name] == nil then
			table.insert(unknown, tostring(name))
		end
	end
	table.sort(unknown)
	for _, name in ipairs(unknown) do
		table.insert(problems, 'Unknown parameter: ' .. name)
	end

	local status = args.status
	if status == nil or not Provenance.isStatus(status) then
		table.insert(problems, 'Unlabelled')
	elseif not isListed(spec.status.values, status) then
		table.insert(problems, 'Status not allowed for this type')
	end

	local commit = args.commit
	local needed = spec.commit.required
		or (spec.commit.requiredWhen ~= nil and status == spec.commit.requiredWhen)
	if commit == nil or commit == '' then
		if needed then
			table.insert(problems, 'Commit missing')
		elseif commit ~= nil then
			table.insert(problems, 'Commit not 40 lowercase hex')
		end
	elseif spec.commit.format == 'hex40' and not isHex40(commit) then
		table.insert(problems, 'Commit not 40 lowercase hex')
	end

	if spec.evidence ~= nil then
		local evidence = args.evidence
		if evidence ~= nil and (not Provenance.isTier(evidence) or not isListed(spec.evidence.values, evidence)) then
			table.insert(problems, 'Evidence not allowed')
		end
	end
	return problems
end

function p.checkGameSystem(args)
	return check(GAME_SYSTEM, args)
end

function p.checkPolicyAndHelp(args)
	return check(POLICY_AND_HELP, args)
end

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

local function hasProblem(problems, text)
	for _, problem in ipairs(problems) do
		if problem == text then
			return true
		end
	end
	return false
end

local function addRow(tbl, label, value)
	local tr = tbl:tag('tr')
	tr:tag('th'):attr('scope', 'row'):wikitext(label)
	tr:tag('td'):wikitext(value)
end

local function statusCell(args, problems)
	if hasProblem(problems, 'Unlabelled') then
		return 'Unlabelled'
	end
	if hasProblem(problems, 'Status not allowed for this type') then
		return 'Status not allowed for this type'
	end
	return args.status
end

local function commitCell(args, problems)
	if hasProblem(problems, 'Commit missing') then
		return 'Commit missing'
	end
	if hasProblem(problems, 'Commit not 40 lowercase hex') then
		return 'Commit not 40 lowercase hex'
	end
	if args.commit == nil or args.commit == '' then
		return 'Not stated'
	end
	return args.commit
end

local function evidenceCell(args, problems)
	if hasProblem(problems, 'Evidence not allowed') then
		return 'Evidence not allowed'
	end
	if args.evidence == nil or args.evidence == '' then
		return 'Not stated'
	end
	return args.evidence
end

-- Table with a caption (the page title), th scope=row labels, currentColor borders and no colour.
local function render(spec, args, problems)
	local title = mw.title.getCurrentTitle().text
	local tbl = mw.html.create('table')
		:addClass('cimwiki-infobox')
		:css('border', '1px solid currentColor')
		:css('border-collapse', 'collapse')
		:css('width', '22em')
		:css('max-width', '100%')
		:css('margin', '0.5em 0')
	tbl:tag('caption'):wikitext(mw.text.nowiki(title))
	addRow(tbl, 'Page status', statusCell(args, problems))
	addRow(tbl, 'Commit', commitCell(args, problems))
	if spec.evidence ~= nil then
		addRow(tbl, 'Evidence', evidenceCell(args, problems))
	end
	local out = tostring(tbl)
	if #problems > 0 then
		local notes = mw.html.create('div'):addClass('cimwiki-infobox-problems'):attr('role', 'note')
		for _, problem in ipairs(problems) do
			notes:tag('div'):wikitext(mw.text.nowiki(problem))
		end
		out = out .. tostring(notes) .. '[[' .. TRACKING_CATEGORY .. ']]'
	end
	return out
end

-- Entry point for Template:Infobox/Game system.
function p.gameSystem(frame)
	local args = argsOf(frame)
	return render(GAME_SYSTEM, args, check(GAME_SYSTEM, args))
end

-- Entry point for Template:Infobox/Policy and help.
function p.policyAndHelp(frame)
	local args = argsOf(frame)
	return render(POLICY_AND_HELP, args, check(POLICY_AND_HELP, args))
end

return p
