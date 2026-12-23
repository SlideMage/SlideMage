-- SPDX-FileCopyrightText: 2026 Stefan Palan, Jürgen Fleiß
-- SPDX-License-Identifier: LPPL-1.3c+
-- Lua side of the alt-text manifest (ALT_TEXT_NOTES.md, phase 1).
--
-- Loaded from SlideMage_base.tex's "Alt-text manifest" block.
-- This lives in its own .lua file rather than inline in a \directlua{...}
-- argument for one blunt reason: TeX tokenizes that argument *before* Lua
-- ever sees it, so "%" starts a TeX comment and silently truncates the line.
-- Lua string patterns are full of "%" ("%.[^.]*$" to strip an extension),
-- and "#" for table length needs escaping too -- inline, all of that has to
-- be written as \string# and catcode-juggled percents, and one missed escape
-- kills the whole chunk with a syntax error at some unrelated later line.
-- (That is not hypothetical: the first version of this was inline and failed
-- exactly that way, with "attempt to index a nil value (global 'slidemage_alt')"
-- at every \includegraphics because the chunk defining the table never
-- parsed.) In a .lua file none of those characters are special.

slidemage_alt = { by_name = {}, by_stem = {} }

-- Each entry is { role = "...", short = { en = "...", de = "...", ... },
-- source = { en = "...", de = "...", ... } }: one short alt text and one
-- source per language column of the CSV (status_xx, short_alt_xx,
-- source_xx; en and de always, then the project's other languages --
-- content languages plan, 2.4). role stays a single shared field, since
-- decorative/informative is a property of the picture, not of which
-- language is being read. The short alt is what the
-- invisible-text layer (phase 5) emits next to an informative image; the
-- role is what phase 1 uses to mark a decorative one as an /Artifact;
-- source (added phase 6 step 3) feeds the per-frame "Image source(s):"/
-- "Bildquelle(n):" auto-footnote further below. Which language's text
-- actually gets used is decided per-call by slidemage_alt.altText/
-- recordSource's own `language` argument (the compiling deck's
-- \SMDeckLanguage), not by anything stored here.

-- Minimal RFC-4180-ish field splitter: handles quoted fields with embedded
-- commas and doubled quotes, because every short_alt/source column can
-- contain both once the SlideMage review tab writes them. A trailing
-- empty field is not reported, which is fine -- a missing column reads as
-- "". The columns are found by the header's names (image, role,
-- short_alt_xx, source_xx); the status_xx columns are for SlideMage's own
-- UI, not compile-time gating -- see alt_images.py's own docstring.
local function parse_line(line)
	local fields, pos, len = {}, 1, #line
	repeat
		if line:sub(pos, pos) == '"' then
			local buf = {}
			pos = pos + 1
			while pos <= len do
				local c = line:sub(pos, pos)
				if c == '"' then
					if line:sub(pos + 1, pos + 1) == '"' then
						buf[#buf + 1] = '"'
						pos = pos + 2
					else
						pos = pos + 1
						break
					end
				else
					buf[#buf + 1] = c
					pos = pos + 1
				end
			end
			fields[#fields + 1] = table.concat(buf)
			local comma = line:find(",", pos, true)
			if not comma then break end
			pos = comma + 1
		else
			local comma = line:find(",", pos, true)
			if not comma then
				fields[#fields + 1] = line:sub(pos)
				break
			end
			fields[#fields + 1] = line:sub(pos, comma - 1)
			pos = comma + 1
		end
	until pos > len
	return fields
end

-- Candidate paths, because a deck compiles either from the project root or
-- from inside decks/ (see README.md on \input@path/\graphicspath), and Lua's
-- io.open resolves against the process working directory -- which latexmk's
-- $do_cd makes the compiled file's own directory. kpathsea's fallback search
-- does not cover a .csv, so the two locations are tried explicitly.
local CSV_CANDIDATES = { "media/alt-text.csv", "../media/alt-text.csv" }

function slidemage_alt.load()
	for _, path in ipairs(CSV_CANDIDATES) do
		local handle = io.open(path, "r")
		if handle then
			local columns = nil   -- header name -> column number
			for line in handle:lines() do
				line = line:gsub("\r$", "")
				if columns == nil then
					columns = {}
					for index, name in ipairs(parse_line(line)) do
						columns[name] = index
					end
				elseif line ~= "" then
					local fields = parse_line(line)
					local image = fields[columns.image or 1]
					local role = fields[columns.role or 2]
					if image and role and image ~= "" then
						local name = image:match("([^/\\]+)$") or image
						name = name:lower()
						local stem = name:match("^(.*)%.[^.]*$") or name
						local entry = { role = role, short = {}, source = {} }
						for column, index in pairs(columns) do
							local kind, code = column:match("^(short_alt)_(%a+)$")
							if kind == nil then
								kind, code = column:match("^(source)_(%a+)$")
							end
							if kind == "short_alt" then
								entry.short[code] = fields[index] or ""
							elseif kind == "source" then
								entry.source[code] = fields[index] or ""
							end
						end
						slidemage_alt.by_name[name] = entry
						if slidemage_alt.by_stem[stem] == nil then
							slidemage_alt.by_stem[stem] = entry
						end
					end
				end
			end
			handle:close()
			return path
		end
	end
	return nil
end

-- Matching is on the basename (lowercased -- this is a Windows project and
-- the filesystem is case-insensitive), falling back to the extensionless
-- stem, so "media/foo.png", "../media/foo.png" and a bare "media/foo"
-- (graphicx picking the suffix itself, as the institution preambles do) all
-- resolve to the same row.
function slidemage_alt.lookup(reference)
	reference = reference:gsub("\\", "/")
	local name = (reference:match("([^/]+)$") or reference):lower()
	local entry = slidemage_alt.by_name[name]
	if entry then
		return entry
	end
	local stem = name:match("^(.*)%.[^.]*$") or name
	return slidemage_alt.by_stem[stem]
end

function slidemage_alt.role(reference)
	local entry = slidemage_alt.lookup(reference)
	return entry and entry.role or ""
end

-- TeX specials, escaped rather than stripped, so the alt text a screen
-- reader speaks is exactly the text the author reviewed. Backslash first:
-- escaping it afterwards would also escape the backslashes just inserted.
function slidemage_alt.escape(text)
	text = text:gsub("\\", "\\textbackslash ")
	text = text:gsub("([%%%$&#_{}])", "\\%1")
	text = text:gsub("%^", "\\textasciicircum ")
	text = text:gsub("~", "\\textasciitilde ")
	return text
end

-- Emit the short alt for an *informative* image, or nothing at all.
-- Decorative images are silenced by the /Artifact marking instead, and an
-- image with no short alt yet contributes nothing -- so this degrades to
-- today's behavior until the manifest is filled in.
-- Sets a TeX conditional and stashes the text in a macro, rather than simply
-- printing it. The caller has to know whether there *is* any alt text before
-- it opens the invisible-text box: otherwise an image with no description yet
-- still emits the "Image: " prefix, and a screen reader announces an image
-- and then says nothing about it -- worse than staying silent.
--
-- `language` (a code such as "en", "de", "fr": the compiling deck's own
-- \SMDeckLanguage, passed through by the \includegraphics wrapper) picks
-- which column to read. Unlike source below, short_alt has no fallback:
-- an untranslated short_alt just means no invisible alt text for that
-- image in that language, same as an empty English one does today --
-- real "is this deck's alt text complete" gating belongs in the
-- SlideMage review UI, not here.
function slidemage_alt.altText(reference, language)
	local entry = slidemage_alt.lookup(reference)
	if entry == nil or entry.role == "decorative" then
		return
	end
	local raw = entry.short[(language or "en"):lower()]
	local short = (raw or ""):gsub("^%s+", ""):gsub("%s+$", "")
	if short == "" then
		return
	end
	tex.sprint("\\SMAltHasTexttrue\\def\\SMAltShort{"
		.. slidemage_alt.escape(short) .. "}")
end

-- Called once per \includegraphics. Sets the TeX-side conditional rather
-- than returning a string, so the caller never has to string-compare in TeX.
function slidemage_alt.mark(reference)
	if slidemage_alt.role(reference) == "decorative" then
		tex.sprint("\\SMAltDecorativetrue")
	end
end

-- ---------------------------------------------------------------------------
-- Per-frame "Image source(s):" auto-footnote (ALT_TEXT_NOTES.md phase 6
-- step 3)
-- ---------------------------------------------------------------------------
-- Unlike short/alt above, source applies regardless of role -- a decorative
-- Midjourney illustration still needs attribution -- so recordSource() is
-- called unconditionally from the \includegraphics wrapper and from
-- tikzillustration (as "tikz:ID"), for every image, not just informative ones.
--
-- frame_sources is an ordered list (first-appearance order, matching
-- reading/content-stream order the same way the alt-text layer already
-- does) and frame_sources_seen is a parallel set, so the same image used
-- twice in one frame (or two different images that happen to share
-- identical source text, e.g. two panels of one figure) contributes its
-- source only once. Reset once per \begin{standardframe} pass -- beamer
-- replays a frame's whole body once per overlay step, and standardframe's
-- own opening code already resets its side-footnote box the same way on
-- every one of those replays (see \SMClearSideFootnotesBox), so this
-- follows the identical pattern: every overlay step of a multi-step frame
-- sees the frame's full, identical set of images (only their *visibility*
-- is gated per step, not whether the \includegraphics call itself runs),
-- so the emitted footnote is the same on every step too -- consistent with
-- how a hand-authored \source{} written outside any overlay conditional
-- already behaves.
slidemage_alt.frame_sources = {}
slidemage_alt.frame_sources_seen = {}

function slidemage_alt.resetFrameSources()
	slidemage_alt.frame_sources = {}
	slidemage_alt.frame_sources_seen = {}
end

-- `language` picks the source column the same way altText() above picks
-- the short alt text. SlideMage writes each language's source already
-- resolved (alt_images.ImageEntry.source_in(): the language's own, else
-- the one it falls back to), since most citations are proper nouns/
-- publication names ("KAL, 1989, Baltimore Sun") that don't need
-- translating; an empty or missing column falls back to English here,
-- for a CSV written before a language was added.
function slidemage_alt.recordSource(reference, language)
	local entry = slidemage_alt.lookup(reference)
	if entry == nil then
		return
	end
	local source = entry.source[(language or "en"):lower()]
	if source == nil or source == "" then
		source = entry.source.en
	end
	source = (source or ""):gsub("^%s+", ""):gsub("%s+$", "")
	if source == "" then
		return
	end
	if not slidemage_alt.frame_sources_seen[source] then
		slidemage_alt.frame_sources_seen[source] = true
		slidemage_alt.frame_sources[#slidemage_alt.frame_sources + 1] = source
	end
end

-- Strips trailing period(s) (plus any trailing whitespace) from one source
-- entry before joining -- most stored citations already end in "." (e.g.
-- "Source: Datastream."), some don't (a bare \fullcite{key} call), and
-- joining raw would produce a stray ".." wherever a period-ending entry
-- isn't last. Normalizing every entry to no trailing period, then joining
-- with ". " and adding exactly one final period, gives a clean result
-- regardless of how any individual entry was originally punctuated.
local function strip_trailing_period(text)
	return (text:gsub("%.+%s*$", ""))
end

-- Sets a TeX-side conditional plus a stashed macro, same pattern as
-- slidemage_alt.altText above, rather than tex.sprint-ing a \source{...} call
-- directly -- keeps "whether/how to call \source{}" a TeX-side decision
-- (SMEmitImageSourceFootnote below) rather than baked into this string.
-- Deliberately NOT run through slidemage_alt.escape(): unlike the invisible
-- alt-text layer (which types literal PDF-string glyphs via a raw
-- \pdfextension primitive and therefore needs every TeX special character
-- escaped to appear as its own glyph), this text is fed back into the real
-- TeX token stream and expanded as ordinary LaTeX -- \href{}/\fullcite{}
-- calls inside a stored source value need to actually execute as macros,
-- exactly as they would if hand-typed inside a \source{...} call, which is
-- literally where this text was extracted from.
function slidemage_alt.emitSourceFootnote()
	if #slidemage_alt.frame_sources == 0 then
		return
	end
	local parts = {}
	for i, source in ipairs(slidemage_alt.frame_sources) do
		parts[i] = strip_trailing_period(source)
	end
	local joined = table.concat(parts, ". ") .. "."
	tex.sprint("\\SMImageSourcesHasTexttrue\\def\\SMImageSourcesText{"
		.. joined .. "}")
end
