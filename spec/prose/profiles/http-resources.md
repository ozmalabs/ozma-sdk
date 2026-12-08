# HTTP resources in the storage graph (draft)

An HTTP or HTTPS URL can be opened through the same [storage graph](storage-graph.md)
and [OzmaFS open](ozmafs.md#an-open-file-is-a-lease-on-data) as a local entry or
a Git reference. A website document is an item supplied by an HTTP provider.
The caller uses normal resolve, read, follow and cache operations where the
binding supports them. It does not need a separate web-document API.

## Resource, locator and representation

- Preserve the requested URL, effective URL, redirect evidence and provider
  scope. A URL is a locator; an origin-supplied stable identifier can establish
  item continuity when the binding can verify it. Similar URLs, redirects and
  matching bytes do not by themselves establish shared identity or authority.
- An HTTP response represents the resource under a selected request context.
  Bind representation identity and cache reuse to negotiated variants, `Vary`,
  audience and authorization. A language or encoding variant is not necessarily
  the same bytes. Treat a fragment as a view selector; it is not sent to the
  server. Do not disclose credentials or sensitive URL components in graph,
  index or log projections.
- HTTP validators are scoped to the selected origin and representation. A
  strong ETag can validate a representation under its HTTP semantics; a weak
  ETag or Last-Modified value does not prove byte equality. Validators do not
  guarantee historical retrieval. A pinned open requires an immutable version
  the binding can retrieve or an authorized, verified retained copy. If it
  cannot serve those bytes, return unavailable rather than reading the current
  URL in their place. Combine byte ranges only with evidence that they belong
  to the same representation and byte coordinate space.

## Open, sharing and observation

A native editor can open a shared URL. The broker resolves its provider and
effective authorization, then opens the document with the requested semantics.
An ordinary HTTP read does not confer mutation, presence, or collaboration
authority. An authenticated document service can separately advertise guarded
updates or a collaboration session for the same item. Discover their bindings
and verify their authority before sending credentials or edit operations.

An ordinary web origin may support conditional revalidation without a complete
change stream. Declare poll freshness and incomplete coverage; never fabricate
an open-to-stream boundary. A provider with a qualified feed or collaborative
session can offer stronger follow. Honor HTTP cache directives alongside Ozma
policy, including restrictions on persistence, revalidation and reuse between
callers. Prefetch and offline reuse require their own authority. Scope network
access and recheck destination and credential policy at redirects; neither
following a link nor discovering it in an index grants access to its target.

## Workspace providers

Google Workspace, Microsoft 365, ownCloud and other workspace systems are
first-class providers of graph data and operations. A share URL is one route
into a workspace, not the workspace's data model. Represent scoped provider
instances, drives or libraries, collections, items, revisions, representations,
shares and collaboration bindings. Use typed relationships for containment,
shortcuts, effective access, shares and provenance. Represent comments, tasks
or other linked records when the provider exposes them under a declared
contract. Keep workspace identities and permissions scoped to their native
authority. A rendered/exported document is one representation of an item;
it does not necessarily preserve editable structure, history or collaboration.
[Document IR](document-ir.md) describes the native document structure and
what a projection or export preserves.

| Provider | Example graph mapping and boundary |
|---|---|
| Google Workspace | Drive items, shared drives, parent and shortcut edges, sharing, provider-supported revisions and change feeds. A native Docs item can offer an editor binding and distinct export representations; an export does not confer edit access or preserve the live session. |
| Microsoft 365 | Microsoft Graph sites, drives and drive items, including SharePoint libraries and OneDrive, with versions, links, permissions and delta where available. Office editor/co-authoring is an advertised binding, not a consequence of resolving a drive item. |
| ownCloud | Server/space or storage scope, files and collections, shares, versions and capabilities as exposed by that deployment. WebDAV can provide file operations; an office integration can separately supply browser editing or co-authoring. Do not infer feed or editing support from WebDAV alone. |

Two links can resolve to the same scoped native item while conveying different
grants. Preserve those relationships separately and apply the caller's
effective access on resolution, search, and open. Sharing, shortcut traversal,
copying, and rehosting do not carry permissions across provider boundaries by
default. Delegated search and change providers declare fields, watermark,
coverage and resync behavior. Missing permission or provider coverage is an
explicit boundary, not evidence that no item or edge exists.

Use the [Storage IR translation report](storage-ir.md#translation-loss-and-cross-layer-features)
when replacing or exporting a workspace binding. For example, a DOCX export
may satisfy an authorized document read while losing comments, revision history,
active participants or live co-authoring. Report each required distinction and
decline substitutions that cannot preserve a hard requirement.

## Discovery and qualification

HTTP resources use the [common search and indexing model](storage-graph.md#search-and-indexing).
A provider may index an authorized crawl, delegate to a site search API, or
contribute an individual URL as an observation. Keep resource locators,
representations, source provenance and coverage separate. A search hit is not
a fetched copy; a stale snippet does not prove current content or authority.

Qualify the same open against a local document, a static HTTPS resource, and
an authenticated shared document. Exercise variants, redirect authorization,
validator changes, pinned reads after replacement, missing change coverage,
and stale or incomplete search results. Add provider-specific fixtures for
sharing scope, native identity versus share links, editable versus exported
representations, and search/change coverage. Qualify mappings against authorized
deployments separately. This is a draft binding model; providers and their
conformance fixtures remain to be implemented.
