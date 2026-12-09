# Quality: what went wrong, why, and what stops it now

Every unintended result gets a row here: what happened, the root cause, and the fix that keeps it from
happening again. A fix is a change to the studio (a prompt guard, a check, a default, a rule), not a
promise. Lessons that apply to pictures also live in `app/lessons.py` (built in) or are added from the
app with **Report a problem** (saved per installation in `data/lessons.json`).

## How a new picture is protected now

1. **Before generating:** the product card (real-part close-ups, facts, never-show list) and every lesson's
   guard sentence go into the prompt; the product's own facts come last.
2. **Several takes:** make 2 or 4 and compare them side by side with the real-part photos.
3. **After generating:** with automatic review on (brand kit, needs Claude on the computer), Claude checks
   the picture against the real photos and every lesson. A picture that fails never replaces the one in
   use on its own; it waits under Pick with the reasons. Without Claude, the same checks show as a checklist.
4. **When something still slips through:** Report a problem marks the picture failed and turns the
   problem into a lesson for this product or for all of them. Fix part repairs only the painted area.
5. **Sign-off:** maker, then art director, then client (through a link, no account); a change asked for at any
   stage goes back to the maker with the note. If any picture changes after the client approved, the approval
   no longer stands and the run goes back to the maker.
6. **Nothing is chosen for the user:** the studio and the assistant never switch a picture the user did
   not pick; Undo always brings the previous one back for free.

## Automatic tests
`tests/` re-checks the fixes above offline (mock provider, synthetic images, no credits): partial edits
keep everything outside the mask, failed pictures never replace the one in use, new pictures wait to be
picked, Undo works, reports become lessons, ad words never cover the product, overlapping edits don't undo
each other, videos are fully rendered, a set check marks the picture that differs and drops the mark once it is replaced. On the Mac: double-click `check-mac.command` after an update.

## Clips
Every generated clip gets a local motion check (free, a few seconds): does it start on the picture it was
made from, sudden jumps, flicker, and, once the product is marked on the first frame, whether the product
keeps its shape from moment to moment. Problems are listed with the second they happen; a contact sheet of
the moments goes with it, and Claude can check that sheet against the lessons (about $0.08).

## Shapes
Other shapes (9:16, 4:5, 1:1, 16:9) are cut from the film by following the product's path from the motion
check: a calm pan that always keeps the whole product inside with a margin. When it can't (the product is too
big for the new frame, the crop would keep under half the picture, its place is unknown, or the tracker lost it)
the whole picture goes on a blurred fill and the reason is given. Never a centre crop. Captions are added after
reshaping, sized for each shape.

## Finding the product
Where the product is in a picture comes from, in order: a person's mark (always wins), a free local match of the
product photo's own marks (SIFT + a perspective fit, only when enough points agree and the outline makes sense),
then Claude (about $0.02, automatically only when automatic checks are on in the brand kit, otherwise a button).
Colour is never used. Automatic marks show as "found automatically, check".

## Camera moves
The motion check on every clip is pooled by video model and camera move (named in the storyboard, or read from
the brief). A move is called "Avoid" for a model only with at least 5 clips and 90% certainty that over 30% have
a motion problem; the storyboard then marks it, says what went wrong and which move did better, and repeats it
before video credits are spent. Clips made before the check can be checked later, free.

## Films: stills first
**Storyboard film** makes each shot as a still first (about 7 credits): pick, remake, mark the product,
approve. Only approved stills are turned into motion, with a named camera move and a line that holds the
product's shape; a still that failed its check can't be approved. Each clip gets the motion check; a shot
that already has clips is not animated again unless asked; the picked clips are joined in order.

## Sound
A voiceover script is timed against the film before any voice is paid for (words or Korean syllables per
second plus pauses): it fits, needs a slightly faster read (up to 1.15x), or must be cut, and then it is
refused. Brand words are said as the brand kit says (written = said) while captions keep the written name.
Music dips under the voice; the finished film is set to -14 LUFS / -1 dBTP in two passes and measured;
captions are timed to the real voice, burned in with the brand text font above the bottom bar, plus SRT.
Any finished video (a launch film, a social cut, a single clip, a storyboard film) can be finished this way.
A video that already has a voiceover has its own sound removed under a new voice (two voices at once is
refused); otherwise its sound can stay quietly under.
Language versions (Korean, Japanese, Chinese, European languages) get their own timing rules, voice, captions
and level; scripts can be translated by Claude to be said in the same time, brand names kept, no new claims.

## Ad results
Batch ads are named for what they are (project, run, picture, headline, format), in ads.csv and as the image
file names. An ad report (CSV from Meta, Google or TikTok, English or Korean columns) comes back by those
names; headlines, pictures and formats are compared, and a winner is called only with at least 1,000
impressions per option and a 95% chance of being best. The next batch starts from the winners.

## Choosing the video model
People don't know the models, so on Auto the studio picks one per shot (`app/router.py`):
- It reads what the shot needs: a person or hand acting, a moving camera and which move, sound made with the
  picture, length, frame shape, 1080p. Models that can't do it (length, sound, 1080p) are left out.
- Each remaining model is priced and given a chance of a motion problem: a rough starting estimate per model,
  outweighed by the studio's own clips (motion check, Claude's frame review and, above all, a person's
  "Looks right" / "Something's wrong" on the clip) once there are 6 or more for that model and camera move.
- It picks the lowest cost of one usable clip (credits / (1 - problem chance)), or the cheapest or the safest
  when asked, and says why in a line. "Compare" also makes the shot on the runner-up, to see side by side.
- Models (via Runway, formats read from the API's own validation errors, no paid calls): Gen-4.5, Veo 3.1,
  Veo 3.1 Fast, Kling 3.0 Pro, Kling 4.

## Free clips from stills
"Free: camera move on the still" (storyboard Model choice, or the model list when animating one picture) moves
the approved still like a camera on a slider: push in, pull back, slide, tilt, a little handheld sway. Nothing is
redrawn, so the product can't change, and it costs no credits. With the product marked, the move centres on it
and keeps it whole with a margin in every frame; when there's no room for a slide or tilt, it pushes in instead
and says so. Nothing in the picture moves by itself, so it suits calm shots.
With depth (Depth Anything V2 Small, run here, or a stand-in without it) the room moves around the product:
near things travel further than far ones, the product is its own rigid layer with the room sliding behind it, and a soft band of light
crosses the picture, so a still reads as filmed rather than slid.

## Direction
A film needs shots, not one picture three times. Before any still is made the storyboard is checked for direction
(`app/direction.py`): the shot sizes vary (wide, medium, close-up, macro detail, hero), no two neighbours share
size and camera move, there is a close-up of what makes the product special, the film ends on the product, the
product is big enough in each still (from its marked box), a person isn't in just one shot, and the light has a
direction. Presets (Premium product, Reveal, In its place) give a sound shot list and look, filled with the
product and the part on its card worth a macro, and avoid hand actions video gets wrong. Each still is told its
framing from its size, and storyboard films are joined with straight cuts.

## Voices
Preset voices are names with no accent listed. A narrator can be designed from a description (accent, age,
tone) through `/api/voices/design` (measured 50 credits, once) and is then chosen by name like a preset, at
the normal speech price. Designed voices are kept in `voices.json` in the data folder.
- How it's spoken is set before the voice is made (range: steady to expressive; manner: plain to more of the
  speaker), paid with the voice: a ~200-character script is 1 credit a take.
- How it sounds is tuned after, here and free: warmth, edge, breath, soft s, closeness, room, speed, pitch and
  the music level under it, with presets (natural, calm and close, bright, radio). Listen to 6 s first, then
  apply: the film is remixed with the same voice and music; captions follow the new length.
Every depth clip checks itself before anyone sees it: the product must not drift from a plain camera move (optical
flow; 0.08-0.2 px when right, 1.1 px when broken) and the room's shift must not change sharply (0.06-0.22 when
right, 2.5 when torn). If either fails, the clip is made again as a plain camera move and says why. Seams beside
the product couldn't be measured apart from a box sitting on a table, so they are prevented by design: the
product layer is its own outline and the table moves with the room; the pivot is the table where the product
stands, so the box doesn't slide on it.

## Cutting on the beat
Once a storyboard film's music is made, its beats are found (spectral flux, steady pulse by autocorrelation,
60-180 BPM; within a frame on a 120 BPM click track) and each cut is moved back onto the nearest beat within a
second, never stretching a shot and keeping each at least 2.5 s; the shots are joined again and finished from
that. Music without a steady pulse leaves the cuts alone and says so. Free.

## Sound effects
"Sound effects on cuts and actions" (storyboard finish) adds the sound of what a shot shows happening (a latch
pressed shut, a lid closing, a key set down, a zip, water poured) and a soft whoosh only where a fast move meets a
cut. A sound needs something seen to make it: the words "key box" alone put a key sound on every shot, and a click
on a still latch close-up and whooshes on calm cuts sounded random. Each distinct sound is made once (1 credit a second) and placed wherever it's needed, after the cuts have
moved onto the beat.

## Copying an ad's structure
"Copy the structure of an ad you like" (storyboard form) reads a video on this computer, free: its cuts and
shot lengths (colour and frame change against the clip's own typical change, hard cuts and dissolves; a same-room
cut scored 0.195 against 0.02 for motion), each shot's camera move (tracked points fitted to one scale-and-shift per step, so depth,
passing light or a moving hand don't count) and its look (brightness, contrast, saturation, warmth). It fills the
storyboard with the same number of shots, their lengths (applied when joining) and moves, and the look; what each
shot shows is left to fill in. Only structure is copied, never content. Dark ads that light each shot out of black
are cut at the dips to black; a screen recording takes the ad's start and end so the player and other screens
stay out.

## Measuring it
**Quality** (top of the app) counts every picture made, fixed, undone, reported or checked: usable on the first
try, usable in the end, tries and fixes per picture, credits per usable picture, the commonest mistakes and how
reported lessons hold up. **Studio vs a general tool** makes the same pictures with and without what the studio
knows (card, lessons, person for the set) and has a person judge them blind; which way made which shows only
once every picture is judged. Experiment pictures never go into a listing.

## Incident log

| Date | What happened | Root cause | What stops it now |
| --- | --- | --- | --- |
| 2026-12-06 | 20 s dance video failed moderation; 376 credits charged, no output | Long, costly job run without a cheap short test first | Dance template runs a 3 s test first; long jobs are checked on a short slice before the full run |
| 2026-12-06 | Generated car and table looked dirty and worn | Image models default to "realistic", which means wear and grime | Default scene look (premium, spotless); lesson `grime` |
| 2026-12-06 | Hands read as female for a mostly male audience | No people direction in prompts | Brand kit people settings, added to every scene prompt |
| 2026-12-07 | Fake drawn shadows and patches on product cut-outs | Local compositing drew its own shadow | No drawn shadows; backdrop flattened to the paper colour instead; lesson `pasted-look` |
| 2026-12-07 | Closing shot: child-size watch, too-small passport wallet, objects floating above the box (5 failed generations, 35 credits) | No size facts or physics rules in the prompt; no review before showing | Product size on the card; lessons `scale` and `floating`; automatic review |
| 2026-12-07 | AI edit to remove one object also changed the rim, the key and the edges | Image edits redraw the whole picture | Partial edit: only the painted area is taken from the edit, the rest is restored from the original |
| 2026-12-07 | Latch drawn as a curved U-shaped hasp, then as a flat plate, then as a switch plate (3 edits, 33 credits) | The studio did not know what the real latch looks like; the assistant judged it from an open-box photo instead of a closed one | Product card with a close-up of the real closed latch, sent as a reference with every picture; lesson `hardware-shape`; always look at closed-state photos |
| 2026-12-08 | Latch fastened while the lid stood open | No rule about the product's states | Card fact "fastened latch means fully closed lid"; lesson `state-physics` |
| 2026-12-08 | Stitching drawn on a seamless suede lid despite "no stitching" | "Never show X" alone is weak in image prompts | Never-show items are restated as a final check in the prompt; lesson `materials`; review checks every card fact |
| 2026-12-08 | Chrome lip sticking out under the thumb on the latch | Model added a pull tab the real latch lacks; the assistant missed it when zooming | Lesson `hardware-shape` covers protruding lips; review compares hardware with the close-up |
| 2026-12-08 | The assistant switched the listing to a picture the user had not chosen | Acted on its own recommendation | Rule: never switch a chosen picture without the user's word (see CLAUDE.md) |
| 2026-12-07 | Credits spent without explicit approval | No standing rule | Rule: state the credits and get an OK before any paid run (see CLAUDE.md); the app shows cost before spending |
| 2026-12-07 | Videos sent while still rendering | Sent before checking the file | Rule: check duration before sending a video |
| 2026-12-08 | First social ad layouts: headline over the product, offer badge on the lid, logo unreadable over a bright window, crops cutting off the top of the box; none of the checks flagged it | Layout put words on the photo without reserving a zone for the product; checks measured only safe areas and contrast | Words get their own zone; when they would cover the product the scene moves to a panel above (or shows whole when a crop would cut it); new check "words stay clear of the product"; text coverage measured on the actual letters |
| 2026-12-08 | Ad review: after "Product only", the ads went back to the old scene when "Remake reel" was pressed during the change | Two edits loaded and saved the same run at once; the slower save overwrote the faster one | One change at a time per run on the server; the review screen locks its buttons while a change runs; tested by clicking both on purpose |
| 2026-12-08 | Colour-based product locator found only part of the product (or a vase) in several scenes | Grey suede under different light matches walls and props; colour alone can't outline a product | Dropped before release; product position comes from Claude when set up, otherwise layouts never crop into the photo |
| 2026-12-08 | A+ sample sent as a loose contact sheet (one image alone on the right); the duplicate-photo warning missed pictures that defaulted to the product photo | No page preview existed, so the assistant improvised one; the duplicate check counted only photos the user added | The template now makes an A+ page preview (modules stacked, words where Amazon shows them); the duplicate check counts every picture the page will show; tests cover both |
| 2026-12-08 | Watch added by a partial fix came out half see-through | The AI drew part of the watch outside the painted area; restoring the original outside the paint cut through it | Objects the edit draws across the painted edge are kept whole (within a limit); when the AI redraws far beyond the paint (a whole hand) compositing can't save it: undo and regenerate instead |
| 2026-12-08 | "Being changed" flag stayed on after a fix finished, blocking Undo | After the new picture check, the run was re-read and the cleared flag was lost | Flag cleared again after the re-read; test now waits for the flag to clear and runs Undo |
| 2026-12-08 | Key-in and latch scenes showed different people (one wrist with a watch, one without) | Scenes generated one by one with no shared person reference; the watch was later changed in one scene only | Brand kit states the watch; scenes regenerated with the person and product references (in progress) |
| 2026-12-08 | A new-scene request was refused (nothing charged) | Prompt parts (look, people, lesson guards, person reference, product card) added up to 3229 characters, past the 3000 limit | Shorter guard wording; prompts are built within a budget that drops the least important parts first, never the step, product facts or person; test with an oversized card |
| 2026-12-08 | Regenerated key-in scene (B): latch loop standing up like a handle on the open lid, bright white lining (real one is champagne gold), a different table and sleeve from the rest of the set | The card had only a closed-latch photo and no lining colour, so the model guessed the open state and the inside; the person reference carried the person but not the room; the review never compared scenes with each other | Card checks list what pictures would guess at (no open-state photo when steps open the box, no inside colour, no size) on the card and the run; lesson `open-state`; the person reference now also asks for the same room, table and light; the review gets the person reference and a `same-person` check (person, watch, sleeves, setting) |
| 2026-12-08 | Set consistency: different sleeves, tables and watches across one listing were found only by the user | Each picture was checked alone, never next to the others | **Compare the whole set** on the listing review: every picture side by side with the person for the set; with Claude, one check (~$0.12) marks each picture that differs and why; the mark shows on the picture and in Whole set until that picture is replaced |
| 2026-12-08 | First quality-dashboard test hung | Saving an experiment held a lock while logging an event, which waits for the same lock | Separate locks for the event log and experiments; the blind-experiment test runs the whole flow |
| 2026-12-08 | First real experiment ran out of Runway credits partway: 7 of 8 pictures made (49 credits), one failed | The studio never looked at the account balance before sending a batch | Before a batch (experiment, several new pictures) the studio reads the Runway balance (free) and refuses, sending nothing, when it is short; Quality shows the balance and disables Start |
| 2026-12-08 | Experiment: both studio pictures of step 2 came back as near copies of the picture already in use (user spotted 3 and 4 were the same) | Step 2's picture was the person reference for the set, so remaking step 2 sent that very picture as a reference and the model echoed it; nothing compared new pictures with their references | A picture is never sent as its own person reference (prompt line dropped too); experiment pictures that nearly copy the picture in use or the person reference are marked and left out of the result |
| 2026-12-08 | Experiment picture 2 (plain way) showed three hands on one box | Nothing in the plain prompt limits hands; the studio's hands lesson asked about fingers, not how many hands | Lesson `hands` now says one person, at most two hands, and the check counts hands and follows each to an arm |
| 2026-12-08 | First real ad batch: "Three layers of military-grade shielding" was held only for the layer count; "military-grade" itself passed | The claim check knew absolute and ranking words but not grade or test claims | "Military-grade", "lab-tested", "clinically", "Faraday-certified" now need a named standard and a report; the batch holds any ad that fails a check, with the reason |
| 2026-12-08 | Ad batch without Claude: every ad used the small "photo above the words" layout, and marking the product on the real scenes did not change it | Listing scenes are square with the product filling 60-90% of the frame: no full-frame crop keeps the product whole and the words off it. The batch didn't say why | Products can be marked by hand (free; used before Claude). When a marked scene still can't fill the frame the batch says so and what kind of shot would (wider or taller, calm space above or below the product) |
| 2026-12-08 | Found on an earlier Gen-4.5 clip ("slow cinematic push-in" on headphones): at 0.8 s the headphones collapse into one cup, at 1.0 s the shot cuts to a close-up. Nobody noticed at the time | Clips were never checked; a person had to watch every second | Motion check on every generated clip finds the jump at 1.0 s on its own and, with the product marked, the shape change at 0.8 s; the launch film notes any shot with a problem; tests cover morph, stretch, flicker and cut, and a clean clip stays quiet |
| 2026-12-08 | Found before use: Korean captions would have been empty boxes | The bundled caption font (Jost) has no Hangul and nothing checked that the font could draw the script | Captions check the font has every letter; if not, a system font for that script is used (Apple SD Gothic Neo / Hiragino / PingFang on Mac, Noto CJK and others on Linux), or only the SRT is made with a note; test renders Korean and Japanese |
| 2026-12-08 | While building reshaping: a flat-colour product was lost by the tracker and the 1:1 crop followed empty background, cutting the product out completely | The crop trusted the tracked path without checking how sure the tracker was | A crop only follows a path where the product looks like itself from moment to moment (similarity 0.6 or more) all the way; otherwise the blurred fill is used; test with a flat product and one that moves off-centre |
| 2026-12-08 | The free local product finder matched a synthetic product exactly but found nothing in the 3 real generated scenes that show the box | Generated stills redraw the product, so its fine marks differ from the photo, and grey suede has few marks; the finder correctly refused rather than guess | The local match stays as the free first try (it works on real photos and faithful renders); Claude is the second step; a person last. Nothing is marked when unsure; test covers found, not found, and a person's mark never being replaced |
| 2026-12-08 | First real storyboard stills (21 credits): shot 2 drew the base latch as a hanging U-loop and put the box on black marble with a navy sleeve; shot 3 showed the lining between lid and base while the latch was being fastened | The assistant's shot wording: "the latch hangs undone" invited invented hardware, "closes the lid and fastens the latch" asked one still for two moments; the stills were made at the same time so none could follow the first one's room | Shot wording is checked before stills are made (loose/hanging hardware, close-and-fasten, sequences) with a reason and a rewrite hint; the first still is made first and given to the rest as the place reference (same room, table surface, light, sleeves); the lid rule now names the lining gap; tests for each |
| 2026-12-08 | Real still: the warm-grey shield lining (measured #89817b, saturation 0.06) came out tan (#a38972, saturation 0.21); the user: "not that yellow" | The product card described the colour in words ("warm, slightly gold champagne"); image models overdo words like gold, champagne and beige | Product cards hold colours measured from the real photo (Pick a colour: drag over a plain patch), named without hue words when nearly grey, and the prompt asks to match them and not exaggerate; loud colour words without a measured colour are flagged on the card; the real card now has the lining, rim and suede measured; test |
| 2026-12-08 | Real still of closing the box: a wide band of lining between lid and base, and a barrel-shaped latch; the user: the lining never rises that far and a latch can't work that way | The only whole-product reference was the open-box photo, so the model copied its raised lining and split latch into a closed scene (the rule "closed scenes need closed photos" was in CLAUDE.md but not in the storyboard); the card had no facts about how the lining and latch fit together; the long card pushed the lesson guards out of the prompt | Each shot is read as open or closed and gets references in that state (a whole closed photo replaces the open main photo; with only close-ups, they lead and the open photo goes last, said to be the other state); the card says how the lining frame and latch halves fit; a missing whole closed photo is flagged; the never-show list is stated once and the written people line gives way to the person photo, so the guards stay in; test |
| 2026-12-08 | A real photo of the closed box was already in the studio but never reached the closed shot | It wasn't on the product card, and a part label containing "latch" ("box closed, front, latch fastened") was read as a close-up, not a whole-product photo; an old part label also carried the loud word "champagne" into prompts | Whole-product photos are told from close-ups by what the label names (box, whole, front) first; the real card now holds the closed box and the open latch plate; labels kept plain; test |
| 2026-12-08 | Real still: the car key carried a logo like a real car maker's; the user spotted it | The logo lesson was a review question only, never in the generation prompt, and car keys, watches and cars are props models brand by default | Prompts now say props are unbranded (keys, watches, cars, phones) and the check names them; storyboard stills can be fixed in part (only the painted area changes) with the result offered as a new take; test |
| 2026-12-08 | First real clips (180 credits): shot 2's car key hung under the fingers as if magnetic and the hands came and went; shot 3's hand slid over the latch, which moved as one block instead of two halves. The motion check said "ok" for both, the UI called them "Steady", and the assistant reported them as passed | The shots asked the video model for small-hand physics (dropping a key, pressing a latch) it can't do; the video prompt carried only the shot sentence, never physics or the card's facts about the latch; the motion check finds glitches (cuts, flicker, melting) but can't judge whether an action is physically right, and its "ok" was read as approval | Shot wording warns before stills and again before animating on worked mechanisms (press/snap the latch) and dropped or tossed objects, with a rewrite; video prompts add a physics rule when a hand acts and the card's facts for the parts the shot names; the motion check finds a hand on the product (skin inside the followed box) and then says "worth a look", never ok, with the times to watch; "ok" now reads "No glitches" (watch the action yourself); the Claude video review asks a physics question; CLAUDE.md: never call a clip passed from the motion check alone; tests |
| 2026-12-08 | Remaking shots 2 and 3 (28 credits): 3 of the 4 new stills never appeared; all 3 were good | Each new still was compared with the shot's old still and dropped as a "near copy" under 15 grey levels; shots in the same room (the place reference) differ by only 7-13, so different pictures looked like copies | A storyboard keeps every paid still for the person to judge; the 3 were put back (free); test forces a look-alike and checks the still is kept |
| 2026-12-08 | Building model choice: the two clips the user rejected (key stuck to the fingers, latch sliding as one block) counted as good clips for Gen-4.5, so a static shot would have gone back to it; "Close view of the closed box" was read as a hand closing it | What the studio learnt came only from the motion check, never from a person; the hand words included "open" and "close", which usually describe the product | A person's verdict on a clip (free) beats every check in what the studio learns, and a rejected clip is never offered as the pick; the three real clips now carry the user's verdicts, and the static shot moved to Veo 3.1 Fast at the same price; hand words are only people and verbs only people do; tests |
| 2026-12-08 | The free film from the stills looked cheap to the user ("both are shoddy") | The assistant's direction: three shots at the same distance and angle of the same box, the product 8% of a tall frame, flat light, a hand in only the first shot, and dissolves between near-identical frames; the storyboard had no idea of shot size, and its own example asked for a dropped key and a latch clicking shut | Direction check before stills (sizes, look-alike neighbours, a detail shot, ending on the product, product size, people, light) with a fix for each; presets with a sound shot list and look; framing per size in the still prompt; cuts instead of dissolves; the example now shows sized shots with no hand actions; the close-and-fasten wording rule no longer fires on "close-up"; tests |
| 2026-12-08 | First preset storyboard (28 credits): the medium shot came back as a copy of the wide shot (1.3 grey levels apart); the template form had shown $0.00 for 4 stills | The first still is the place reference for the rest, and the model echoed it; the prompt never said to take only the room and light from it, and the echo check had gone with the near-copy filter; the template quote had no storyboard line | The place line says to take only room, surface and light, never the framing; a still within 4 grey levels of the place or person reference is kept but marked failed with the reason, so it can't be approved; direction notes flag neighbouring stills that are the same picture; the quote counts the stills; tests |
| 2026-12-08 | The remade medium shot (7 credits) was right in size and room but the box ran into the right edge of the frame | The framing line asked for a size, not for the whole product with space around it; nothing checked a product touching the edge | Framing for medium, close-up and hero shots asks for the whole product with space on every side; direction notes flag a product touching the frame edge; test |
| 2026-12-08 | A still latch close-up (no person in it) was flagged "a hand is on the product from 0.0 to 0.2 s" | The hand finder counted any moment with skin-toned pixels over the product; an oak table in the box and the first frames settling gave a 0.2 s blip | A hand must stay at least half a second to count; the real hand clips (2.5 and 3.3 s) are still flagged; test |
| 2026-12-08 | First finished film (8 credits): captions showed "and\\" at every line break | The line break was written into the subtitle file with a raw string, which doubled the backslash | Line breaks go through one function that writes a single backslash and N; test burns a two-line caption and reads the file |
| 2026-12-08 | The same film's sound stopped at 13.2 s of 20 s: the music was cut where the voiceover ended | The music dips under the voice through a sidechain compressor, which ends when its key (the voice) ends | The voice key is padded with silence to the film's length; the film was remixed from the same voice and music (no credits); test mixes a 2 s voice over 6 s of music |
| 2026-12-08 | The square and landscape versions put the whole film on a blurred fill | Whether to crop was decided once for the whole film, so one macro shot (product fills the frame) decided for all four shots; the shot after a boundary was also judged by the next shot's first moment | Storyboard films are reframed shot by shot: follow the product where it fits, crop a macro around its detail, blurred fill only where needed; camera moves made here give the product's exact path; shot ends are exclusive; the square version now follows the product in 3 shots and crops the latch macro; a landscape version from a vertical film still keeps only 32%, so it stays on the fill; tests |
| 2026-12-08 | Designing a British narrator voice cost 50 credits; the assistant had estimated 2-5, at most 10 | Runway doesn't publish a voice design price; the assistant guessed from ElevenLabs' own billing and presented the guess as an estimate. The design reads a ~107 s preview sample, charged like speech | Unpublished prices are called unknown, not estimated, and spent only with the user's OK; measured prices are kept in `config.MEASURED_CREDITS` (voice design: 50) so the studio quotes them; CLAUDE.md rule |
| 2026-12-08 | A paid delivery take (range 0.3, manner 0.6, speed 0.9; 1 credit) sounded almost the same as the first take; the user couldn't tell them apart | eleven_v4_turbo responds weakly to stability, style and speed (12.4 s became 12.6 s), and the same close tone over both takes evened out what difference there was | The screen says the delivery settings are a small nuance and points to the free tuning (speed, pitch, warmth) or expression tags ([softly], [whispers]) for a change that can be heard |
| 2026-12-08 | First depth (parallax) clips: the box's lid edge and side moved between the first and last frame, and a tighter cut-out left a ghost line on its left edge | Depth gave the box's front and its lid different values, so parallax bent the product; the GrabCut cut-out missed a side face, which then moved like background | The whole marked area plus a margin moves as one rigid piece and only what's around it gets depth, feathered outward; measured on real clips the product matches a pure camera move (about 2 grey levels, the light band and compression); test compares with a depth-off render and fails without the fix |
| 2026-12-09 | The user saw the first frame of the depth film break: the vase behind the box turned into stacked blocks and the console's left corner bent | The depth effect was centred on the middle of the clip, so the first frame (the one people see first) had the strongest bend; a thin vase sharply nearer than the wall got pulled over a few pixels and tore; the first test used a smooth stand-in depth, so it passed on the broken code too | The effect starts at nothing, so the first frame is the approved still, and grows over the clip; the shift is capped and smoothed over four times its size so nothing tears, and kept off a wider margin around the product; the test now uses a sharp depth step like the real vase and fails on the old code |
| 2026-12-09 | At 0:04 the user saw the vase behind the box bend just above the lid | The product was held still with a soft margin around it, so a vase standing in that margin moved at its top and not at its foot, and sheared | The product is now its own layer (the marked box, plus what sits at its depth in a small margin), composited over the room; the room behind it is filled in and slides behind it as one piece, as with a real camera; test with a stem standing behind the box stays straight to the lid, and catches 9 px of shear on the old code |
| 2026-12-09 | The user then saw three more: the console's front edge broke at 0:02, the far corner of the lid smeared at 0:06, and a notch in the lid's top-left corner at 0:19 | The product layer took a strip of table by depth, and its straight edge broke the table line where the rest of the table moved; the product boxes were estimated by the assistant by eye, saved as a person's marks, and missed lid corners; depth read a lid's far edge as far, and a brightly lit lid as wall | The layer is the product's own outline (GrabCut from the mark with room around it, filled to its convex hull), plus what sits at its depth above its lowest edge in each column (never the table under it); the table moves with the room; eye-estimated boxes are snapped to the outline and saved as automatic, with a CLAUDE.md rule; test: a mark that misses the lid and a straight table edge, which fails on the old code |
| 2026-12-09 | Three broken depth clips in a row were found only by the user's eye, and each fix only covered the spot reported | Nothing checked a depth clip after it was made; the assistant compared frames by hand, spot by spot | Each depth clip is checked automatically (product drift by optical flow, stretch of the shift) and remade as a plain camera move if it fails; the pivot moved to the table under the product (it slid 3.7 px before); a seam metric was tried and dropped because it couldn't tell a broken edge from a box on a table; test renders a correct clip and two broken ones |
| 2026-12-09 | Sound effects (2 credits): the user found the latch click and the cut whooshes out of place (quiet enough not to matter) | The assistant put a click on a still latch close-up \"for emphasis\" and a whoosh on every cut; with nothing moving and calm cuts, the sounds had nothing on screen to come from | Sounds come only from an action the shot shows; a whoosh only where a fast move (handheld, orbit, whip) meets a cut; a calm film gets none and the quote says so; test |
| 2026-12-09 | Reading a public-domain 1950s RCA Victor ad (67 s): one 17.5 s \"shot\" spanning two scenes, 0.1-0.6 s slivers, a cut in our own film moved 0.25 s early once dissolves were added, and one dissolve split in two | Only frame-to-frame jumps counted, so dissolves were missed or cut into pieces; a dissolve's middle replaced a nearby hard cut; a fade-in counted as a shot | Dissolves are found from change over half a second, one region becomes one transition at its middle, two halves of a dissolve within 1.2 s merge, a hard cut's exact time wins, fades at either end aren't shots; the ad now reads as 10 shots with all 9 transitions matching its contact sheet and our film's 4 cuts exact; tests |
| 2026-12-09 | Reading a dark watch ad the user screen-recorded: its 8 shots read as 6 with the first 9 s as one shot, steady watch shots read as handheld, and the player's buttons, the next-video screen and the control centre each counted as a shot | Each shot lights up out of black and fades back into it, so frame-to-frame change stayed tiny (0.01-0.04 against a cut's 0.13+); a 0.74 s macro between a cut and a dip was merged at the 0.8 s rule; while light swept in, 5 of 30 tracked points fit a wild move; nothing let the person say where the ad starts and ends | Dips to black between lit shots are found from brightness; a cut followed by a dip keeps shots down to 0.4 s (a "cut" just after a dip is a shot lighting up and still merges, which kept a coffee splash whole); a step counts for the camera move only when 60% of points agree; the form takes the ad's start and end in a screen recording; tests for each |
| 2026-12-09 | Black-studio storyboard (8 stills, 56 credits): shot 3 drew a second latch on the lid, shots 2 and 5 came back on a wooden table and before a grey wall | The look ("pure black background, one hard light") was ranked below the lessons and dropped for length from all 8 prompts; the near-black first still was sent as the place reference with "same room, same table", so the model invented one; the lid macro said neither open nor closed, so the open-box photo (lid clasp facing up) went with it; the dark first still would also have become the "person" reference for remakes of a storyboard with no people | The look is never dropped for length; a first still with under a quarter of its pixels lit is no place reference; a shot that doesn't say open is drawn closed when the card has closed photos; the first still is the person reference only when a shot shows hands or a person; tests for each |
| 2026-12-09 | Remaking three storyboard shots at once froze the whole studio server; after a restart the three paid stills never joined their shots, which stayed "being made" | Each still collector awaited its checks while holding the run's thread lock, so the next collector blocked the event loop waiting for it (a deadlock one shot at a time never showed); the waiting lived only in memory | Checks run before the lock is taken and the lock is held only to save; on start the studio collects any stills a run is still waiting for; tests remake three shots at once and simulate a restart |
| 2026-12-09 | Remade close-ups of the fastened latch: one with a square plate and screws, one with a hinge column down one side, block-thick, with a screwed band under it; the assistant first passed the second as "the same two-panel latch" until the user pointed at it | A card fact named the base plate's screws (seen only with the lid open) and nothing said fastened hardware hides its fixings; the only latch close-up is straight on, so an angled close-up left the model to invent its sides; the lessons that apply were crowded out of a full prompt (inside-only facts, a hands lesson in a shot with no one, the ad's cutting pace in the look), and the prompt named an open photo that wasn't sent; the assistant compared by overall pattern, not part by part | For every product: lessons "hidden-fixings" and "part-angle"; close-ups are asked to show a part from its reference photo's straight-on angle, and angled close-ups get a wording warning; closed shots leave out inside-only facts and colours; lessons that can't apply are skipped and the rest are trimmed one sentence at a time, the product's own first; the still prompt has no cutting pace and names only the photos sent; CLAUDE.md hardware checklist (outline and bottom edge, thickness, symmetry, knuckles, screws or plates); key box card states the screws are hidden when fastened |
| 2026-12-09 | In the black-studio storyboard, shots 7 and 8 drew the chrome latch dull dark grey with soft shading, like black plastic, while the suede beside it was brightly lit from the front (the user asked whether that colour made sense) | The card said "chrome" but not that it is a polished mirror finish, and the low-key look pulled the metal dark and matte; nothing asked for metal to reflect the scene's light consistently | For every product: lesson "metal-finish" (polished metal mirrors the light, never matte or painted); CLAUDE.md checklist includes the finish against the light; key box card states a bright polished silver mirror finish |
| 2026-12-09 | Animating the black-studio storyboard was refused before anything ran: "prompt: at most 1000 characters" | The clip prompt took every card fact naming a part the shot mentions, with no length limit; the latch facts made longer that day pushed it past the video models' 1000 characters | The clip prompt keeps the action, camera and shape rules and drops card facts from the end until it fits (980); test with a long card |
