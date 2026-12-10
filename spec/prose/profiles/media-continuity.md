# Draft profile: media continuity and viewing order

Resolve a media request to the right level of subject: work, edition,
episode, collection, ordered sequence, or active playback session. A film
franchise is a collection of works, not a television season. An order is a
separate, named and revisioned sequence of works; multiple orders may apply
to the same collection. Provider catalogue order is not necessarily the
requested order.

## User-created playlists

A playlist is a scoped sequence that a user can create by intent. Its name,
membership and order need not exist in any provider catalogue. For example,
“Play the pilot of *The Rookie*, then *Serenity*, then my road-trip mix”
creates a one-off queue. “Save that as Friday Night” gives the resolved
sequence a persistent identity. Creating or editing a saved playlist does
not by itself start playback. Morning routines, franchise viewing orders and
provider playlists can use the same sequence controls when they contain
playable media.

Membership can be explicit or rule-based. “Make a playlist of my unwatched
Friday releases” needs a viewer, a definition of release, and a choice of
when to evaluate membership. Distinguish “save these results” (snapshot)
from “keep this list up to date” (saved rule). Pin the realized order for a
playback occurrence, including any shuffle; retries and resume use that order.
Apply the appropriate grants at both resolution and playback. An unavailable
entry retains its place; a playback policy may offer to skip it.

Give entries stable identities distinct from the works they reference: the
same track may appear twice. Add, remove, move, and insert-next target an
entry and sequence revision. Distinguish editing the current queue from
editing the saved list. Resume records the entry and its within-item position,
so moving a track cannot accidentally resume a different one at the old
index. If the entry was removed, report the change or apply an explicit
continuation policy. Test a duplicate track, a cross-provider queue, and a
saved rule whose results change while playback is paused.

## A playlist of shows: Animal Shows

“Animal Shows” can be a household's curated collection of series. Membership
is an explicit edge from the collection to each selected zoo, veterinary or
documentary series. Episodes belong to their series; adding a new episode to
one of those series need not edit the collection. A genre search can suggest
another series to add, but is not evidence that the household selected it.

Resolve two choices: **which show is next**, then **which episode of that
show is next for these viewers**. For example, a household could rotate among
shows with playable unwatched episodes and take each show's episodes in order.
It could instead prefer a partly watched episode. Record the chosen policy,
the collection cursor, and the applicable viewing history. An evening routine
can help identify the intended collection; it does not itself schedule playback
or merge the histories of people in the room.

“What is the next show in Animal Shows?” previews the selection, ideally
naming both show and episode. Previewing twice must not consume either cursor
or mark anything watched. “Play Animal Shows” uses the same selection if the
inputs are unchanged. Reuse the previewed choice for a shuffled rotation; if
the episode has become unavailable, preserve or revise the choice under the
collection policy. Keep an unresolved viewing profile, a caught-up collection,
and an unavailable provider distinguishable.

## Live events, live TV and programmed channels

The choice that changes playback semantics is **who owns the clock**:

| Subject | What “play” means | What “next” means |
|---|---|---|
| On-demand collection | Start or resume at the viewer's collection and episode cursors. | Preview the next eligible selection for this viewer or group. |
| Live event | Resolve the event identity and its observed state (upcoming, live, ended or unknown). Join a qualified live feed if in progress. Offer a reminder before it starts or a replay after it ends when available. | Consult the event schedule; a scheduled start is not proof the event is on air. |
| Live TV channel | Tune to the current channel output. Report the programme from a scoped guide as scheduled unless actual playout is known. | Look up the following programme on the channel timeline. Account for guide revisions and overruns. |
| Faux TV channel | A playout service expands collections into slots on a channel timeline. Tuning at 20:15 joins the item at its scheduled offset, even when the source is an on-demand episode. | Read the next slot from that playout revision, including any scheduled filler or live insert. |

The same Animal Shows collection can back an on-demand playlist and an
Animal Shows channel. Two viewers tuning the same linear channel at the same
instant share its position; one viewer skipping must not advance the channel
for everyone. Advertise start-over, pause, catch-up, or a private on-demand
fork only where the provider can supply it. Keep channel schedule position,
per-viewer watch history, and authority to edit the schedule separate.

Two useful provider precedents are [ErsatzTV playouts](https://ersatztv.org/docs/scheduling/playouts),
which bind a schedule to a channel and track its progression, and [Tunarr's
scheduling model](https://tunarr.com/configure/scheduling/concepts), which can
fill unused slot time with additional content. Model programme slots, guide
entries, fillers and their timing explicitly. An adapter may expose a channel
for tuning and guide lookup without exposing schedule authoring.

Qualification: preview the evening selection twice, play it, and add a new
episode to a selected series. Compare that result with two viewers tuning a
channel built from the same collection mid-episode. Exercise an overrunning
live event and a filler slot without advancing the household playlist cursor.

### Play until an event starts

“Put on Animal Shows until the game starts” combines playback with an event
boundary. Resolve *Animal Shows* using the household's viewing policy and
*the game* using the current conversation or a known fixture. Ask which game
only if the choice affects the handoff. Watch for that fixture's start while
the playlist plays, including across episode boundaries. If the game is
already live, skip the filler playback.

Distinguish the expected start from observed kickoff: follow a revised start
or delay. If only guide time is available, say so and offer to use that time.
At the boundary, checkpoint the on-demand episode without marking it watched;
for a linear channel, leave the household playlist cursor untouched. Switch
to the game if that continuation is established (for example, the user asked
to watch it); otherwise pause and offer the game. A cancellation or lost
status feed warrants an update rather than claiming the game started.

Bind the handoff to the playback session this request owns. If someone has
since switched the display, a delayed or duplicate start event must not take
it back. Qualification: delay kickoff past the advertised time, then deliver
the actual start twice; verify one checkpoint and at most one tune action.
The [evening trace](../../../conformance/golden/intent-attention-evening.json)
exercises an amendment from switch to notify, TV takeover and duplicate kickoff.
It also exercises a separate optional playlist offer; accepting it saves a
list without changing playback or enabling autoplay.

## Ambient display while idle

“Set the TV to show nice pictures of William when it is idle” is a standing
intent for ambient presentation. Resolve the TV, William's scoped reference,
and an authorized photo source. A curated album, favorites, or an explicitly
approved selection rule can give “nice” a practical meaning. If eligible
sources differ materially in who can see them or what they contain, offer a
private preview or ask which source to use. A name alone does not authorize
face recognition or scanning private libraries.

When an Immich or similar library already provides authorized person groups,
albums, favorites, tags, or scene labels, use those as evidence for selection
within the approved source. For example, a William person group can supply
candidates, and favorites or a family album can help rank them. These signals
approximate “nice”; membership alone does not make every photo suitable for a
shared screen. A private preview can help the owner refine the selection:
“Should I use favorites, or are there kinds of photos you want left out?”

Treat “not in the bath and stuff” as a firm exclusion of bath photos and a cue
that related exclusions may matter. Ask a focused follow-up if needed, such as
“Bath photos, and anything with nudity or changing clothes?” Keep confirmed
exclusions scoped to this slideshow unless the person requests a broader rule.
Apply them before ranking. An absent tag or uncertain classification does not
clear a photo; when available metadata cannot support the exclusion, use an
approved set reviewed against it or leave the uncertain photos out. A private
selection step must not reveal excluded photos or private library categories
on the shared TV.

If the current library metadata is insufficient and an eligible sorting
capability exists, offer to prepare a private selection for review: “I can
sort these into likely slideshow picks and photos that need a look. Want me
to do that?” Explain what the sorter would inspect and where processing would
happen when that matters to the decision. Admitting the sort requires its
own permission to process the photos. Preparing a selection does not edit
the source library, and selecting a photo for review does not clear it for
the TV. Applying tags or changing an album is a separately admitted effect.

If no eligible sorter is available, explain the practical limit briefly:
“I can use your reviewed album, but I can’t sort the unlabelled photos in this
setup.” If the person wants setup help or has enabled these suggestions, send
a detailed message to a permitted personal inbox for later review. Describe
the missing capability, known compatible options, how to enable or connect
one, the required access and where photos would be processed, and how to test
it privately before using it for the TV. Distinguish a known setup path from
an unverified option. The message offers setup; it does not install anything,
grant access, or block use of an already approved album. Use the [attention
policy for optional offers](../core/attention.md#optional-questions-about-future-behavior)
to avoid repeating the same setup suggestion.

Use the TV's supported idle signal and a declared dwell period. An idle TV
is awake and available for ambient use; paused playback or an inactive HDMI
input is not sufficient evidence by itself. The rule does not wake the TV.
Start only while the idle state and applicable audience policy hold. Yield
immediately to normal TV use or sleep, and prevent stale idle events from
taking the screen back. On a shared TV, qualify photos for that audience at
presentation time; library access does not grant display access. If nothing
qualifies, leave the normal idle behavior in place.

Keep the rule reviewable and removable. “Not that photo” can hide an item
from this TV's slideshow without deleting the original or changing another
display's selection. Qualification: use an approved album, resume playback
while the slideshow is starting, replay an old idle event, and revoke album
access while a photo is on screen. Include a favorite tagged as a bath photo
and an unreviewed photo whose metadata cannot establish whether it qualifies.
Verify neither is displayed, normal playback wins, and revoked content is no
longer displayed. With a sorter available, confirm the offer produces a
private review selection without editing the source. With it unavailable,
verify the existing album still works and setup details arrive only on the
authorized personal surface when permitted.

## Position and control

Track the active item and position within it separately from the cursor in
the sequence. Scope checkpoints and completion evidence to the authorized
viewer/profile and edition. Transfer a timestamp across editions only with
a qualified timeline mapping. A shared display does not identify its viewer.

| Request | Intended effect |
|---|---|
| Resume | Unpause the active session, or restore the selected item and its saved checkpoint when resuming a prior session. For a resumed sequence, restore both cursors. |
| Restart this | Seek to the beginning of the current item. Restarting the series or viewing order instead resets the sequence cursor; neither operation erases watch history by implication. |
| Skip forward 30 seconds / skip the intro | Seek within the current item. An intro skip requires a marker for this edition. |
| Skip this episode / next film | Advance the sequence cursor under the selected order. Skipping alone does not mark an item watched. |

Resolve a bare “skip” or “start over” against the active session and pending
conversation. If plausible meanings would move different cursors, clarify.
Expose target, supported control, current checkpoint, and evidence of the new
position or selected item. After a lost reply to a relative seek or advance,
reconcile before retrying; a duplicate command can skip twice.

## Ordered playback and status questions

- **“Play Star Wars in Machete Order.”** Resolve the franchise and named order
  separately. The original order is IV → V → II → III → VI. A user-defined
  extension can include later films; preserve the resolved version rather than
  guessing how to append them. Resolve each work against eligible providers
  when needed. If the next film is missing, report that gap without silently
  skipping it, acquiring it, or falling back to release order.
- **“How many episodes do I have to go on The Rookie?”** Resolve the series
  and viewer; count distinct qualifying episodes against completion evidence.
  State the denominator: for example, released regular episodes through today,
  or only episodes visible in the local library. An in-progress episode still
  counts as remaining; report it separately when useful. Deduplicate copies
  across providers. Distinguish caught up, incomplete catalogue coverage,
  and missing watch history. Do not reveal another viewer's history.
- **“Is there a new ‘what to carry what to burn’ out yet?”** Resolve the words
  against authorized catalogues and prior references without assuming they are
  the title of a TV series. A match might denote an installment whose parent
  identifies the series. Determine what “new” is relative to (last watched,
  last checked, or a previously discussed release). Distinguish announced,
  released in the applicable region, available on an eligible service, and
  added to this library. Give the source scope and as-of time when material;
  ask about the referent or baseline if the answer hinges on it. This question
  does not request playback, acquisition, or a standing release notification.

Qualification should use two profiles with different histories, an alternate
edition with a different timeline, an order with a missing middle film, an
unreleased episode, and a released episode absent from the local library.
Verify read-only questions cause no state change and interrupted controls do
not advance twice.
