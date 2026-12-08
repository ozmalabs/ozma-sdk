# Document IR: native documents and semantic projections (draft model)

Documents are typed items in the [storage graph](storage-graph.md). Document
IR describes their content, structure, and relationships so an editor, index,
renderer or converter can operate at document level. It builds on established
document models. It does not require rewriting an office package, web document
or provider-native document into one universal file format.

## Native models and profiles

| Reference | What it contributes |
|---|---|
| [ODF](https://docs.oasis-open.org/office/OpenDocument/v1.3/os/part3-schema/OpenDocument-v1.3-os-part3-schema.html) and [OOXML](https://ecma-international.org/publications-and-standards/standards/ecma-376/) | Native word-processing, spreadsheet and presentation vocabularies, package parts, styles and relationships. Preserve format revision and native constructs. |
| [HTML](https://html.spec.whatwg.org/) and [CommonMark](https://spec.commonmark.org/) | Established web and lightweight authoring models. Pin the dialect and extensions, including the parser used to interpret them. |
| [JATS](https://jats.nlm.nih.gov/) and [Pandoc](https://github.com/jgm/pandoc/#the-universal-markup-converter) | Structured publishing vocabulary and a practical AST conversion model. A common AST can support editing and search without preserving every source construct. |
| [Google Docs document model](https://developers.google.com/workspace/docs/api/concepts/structure) and other [workspace bindings](http-resources.md#workspace-providers) | Native structured content and editor/session behavior. Keep provider IDs and change/revision tokens scoped to the native API that issued them. |

Start with a structured text profile. A document revision has ordered sections,
blocks and inline content, typed links and asset references, style and layout
associations, and annotations such as comments or tracked changes where
available. Links, styles and annotations can form a graph around the ordered
content. Anchors identify a part or range at a named revision using native IDs
or a profile-defined selector. Carry the coordinate model, such as UTF-16 code
units or tree paths; a selector in one representation is not automatically
valid after conversion or edit. Report unresolved or ambiguous anchors rather
than silently moving a comment to different text. Spreadsheet cells, formulas
and calculation semantics, presentation slide/master relationships, and
fixed-layout pages belong to separate profiles, rather than being flattened
into paragraphs.

Figures, embedded media and rendered page previews can reference [Media IR](media-ir.md)
items. Keep the figure's role and anchor in the source document distinct from
the visual asset and the preview generated from it.

## Storage, editing and indexing

Keep the document item, source revision, semantic projection, rendered or
exported representation, and live edit session distinct. Each projection
identifies the backing source, dialect, adapter revision and authority scope.
An open can request native editing, a semantic document, original bytes, or a
viewable rendering. Negotiate what the selected binding actually supplies.
OzmaFS owns open, pin, publication and observation semantics; a document
protocol owns the edit operations and collaboration model. Display IR can
present a rendition; it is not the authoritative editable source.

An index can target a document, section, revision or an expressly authorized
annotation. Return a revision-scoped anchor and source provenance, and keep
coverage of text, comments and other fields independent. A snippet, count, or
match selected by a private comment can disclose that comment even if the result
projects only the title. Apply the caller's disclosure aperture to both the
predicate and the output.

## Fidelity and qualification

Publish a translation report with separate claims for exact source recovery,
semantic preservation, editability, annotation/anchor preservation, and visual
fidelity. Retain native parts or residuals when authorized; preserved opaque
bytes alone do not qualify native editing or semantic round-trip. A PDF or
office export can satisfy one read intent while failing a requirement for
tracked changes, comments, formulas or co-authoring. Keep sharing, grants and
session state separate from exported content. Treat external assets and active
content as dependencies with their own authority; importing a document does
not activate them.

First SDK work: register a profile and envelope for document snapshots,
anchors and source/residual mappings. Qualify an ODT/DOCX structured-text
slice plus HTML or CommonMark and one authorized native workspace source. Use
the same vectors for headings, lists, tables, links, a comment and a tracked
change. Test native recovery, semantic interpretation and reject-rather-than-
drop separately, including a failed anchor remap after an edit. Add native
editor read/follow and indexing only at their qualified coverage. This is a
draft model and delivery plan; no schema or codecs are registered here.
