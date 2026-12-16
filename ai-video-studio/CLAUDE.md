# Working on Aurum (아우름, formerly Studio Desk)

## Unintended results
When a result is not what the user intended (a wrong-looking picture, a failed job, a wasted credit, a
change the user did not ask for):
1. Find the root cause, not just the symptom: what in the prompt, data, code or process let it happen.
2. Fix the cause in the studio so it cannot recur: a lesson in `app/lessons.py` (guard + check), a
   product-card fact, a default, a check, or code. Then test that fix.
3. Add a row to `QUALITY.md` (what happened, root cause, what stops it now).
4. Tell the user the cause and the fix in a few lines.

## Tests
- Run `python -m pytest -q -n 4 tests` before every commit; all must pass (offline, no credits, about 6 minutes on
  four workers, 13 on one). When the suite grows by minutes, run it with `--durations=20` and fix what is slow in the
  studio's code: two tests took 4 minutes between them from one slow filter (2026-12-13).
- Every bug fixed and every entry in QUALITY.md gets a test that fails without the fix
  (check it by breaking the fix once). Tests use synthetic images only, never real photos.
- A new picture step is run once on a 4K picture in the running studio and timed before it is called done: focus
  matching passed every test on small pictures and took 3.5 minutes on a real one (2026-12-13).
- After a change to a screen, or to the words on one, run `node scripts/phone_sweep.js <the studio's address>`: it
  opens every tab, template form and dialog at phone width in all three languages and lists what is cut off or pushes
  the page sideways. Spanish runs longest. A check written for this must first catch a fault planted on purpose: the
  first sweep reported nothing because it measured against a page the fault itself had widened (2026-12-14).

## Pictures
- Before showing a generated picture, look at it closely against the real product photos: hardware shape,
  physical state (latch fastened means lid closed), materials (no stitching on seamless suede), scale,
  floating objects, hands. Use closed-state reference photos for closed-state scenes.
  Judge hardware from a full-resolution crop beside the real part photo, never from a thumbnail, and go through it
  part by part: outline and bottom edge, thickness (how far it stands out), left-right symmetry, number and place of
  knuckles or hinges, any screw, plate or band the real part doesn't show in that state, and the finish against the
  light (polished metal mirrors the light the rest of the picture shows; dull dark grey beside brightly lit suede is
  paint, not chrome). "Same two-panel latch"
  passed a latch with a hinge column, a block-thick body and two screws under it (2026-12-09).
- Then the background, object by object: is each one whole and placed where a person would use it, not wedged
  against, half-hidden behind or growing out of another object? An empty coat hook jammed against a mirror's rim
  passed a check that looked only at the product (2026-12-12). A wrong background object on a plain wall can be
  removed on this computer, free, before paying for a new picture.
- When removing something that touches another object's edge (a mirror's rim, a frame, a shelf), fill along that
  edge (from the clean parts above and below it at the same distance from the edge), never across it, and before
  showing it compare the edge before and after at full resolution: it must run as smoothly as elsewhere. A hook
  filled from the wall around it left the mirror's rim broken and stepped, and was shown as fixed (2026-12-12).
  Remove the object's shadow with it, and look at the area with the contrast raised (about four times, around the
  wall's brightness): a hook's shadow left behind was stretched along the rim into a crescent that ended in a notch,
  which a normal view hid and the user found (2026-12-12). A shape you can't explain is not "part of the original".
- A flaw found on one face or in one picture is looked for on every face of every picture in the set before any is
  shown again, by measuring (the surface pattern of each face against the real material's, each line of letters, each
  edge), not by eye. The plain lid was fixed on the face the user pointed at while the same box's side and another
  picture's lid stayed plain (2026-12-12). A pattern laid on a face is softened to that picture's own sharpness.
- Measure that lines of letters, a logo and the edges a picture is built on are level (or follow the surface they sit
  on) before showing it; a flaw noticed in a caption ("tilted 1 to 2 degrees; can be levelled") is fixed, not noted.
  A teaser and every lid carried a factory photo's 2° tilt (2026-12-12).
- A diagram of how a product is built shows only what the facts confirm. When a part is unconfirmed (is the visible
  lining one of the layers or a separate one?), ask the user before drawing it, instead of drawing a guess and noting
  the doubt in a caption: a four-layer diagram went out where the box has three, the lining itself being the two
  shielding layers (2026-12-12). Colour swatches come from the finished product's own photos, and every label must fit
  inside the picture.
- An outline you will change a picture inside (a face to recolour, a part to brighten) is drawn over the picture and
  looked at before it is used: a corner read 100 px out turned a patch of wall grey (2026-12-12).
- Proportions come from the reference photos, not from centimetres in the prompt: check that one reference shows the
  whole product inside the frame, and measure the result's height against its width before showing it. A box was 11%
  too tall in every wide picture from a "front" photo cut off at both sides (2026-12-12).
- A product box you estimate by eye is not a person's mark: snap it to the product (`depth.refine_box`) and save
  it as automatic. Eye-estimated boxes marked "person" missed a lid corner and took in a strip of table (2026-12-09).
- Before correcting a picture to a product fact, check the fact against a real photo of that view: a fact read off a
  front-on photo says nothing about a part's sides. A latch's back plate and pin heads, which are real, were painted
  out to match "no screw shows" (2026-12-13). Ask the user for a photo of the real product, whole and at an angle.
- Reshaping a product in a picture is done face by face in perspective, never column by column or with one stretch,
  and every edge is then checked against a straight line drawn over it: a lid's back edge bent where the front meets
  the side (2026-12-13).
- Change only what was pointed at. A difference in how a part is built is settled by a real photo and, if the picture
  is wrong, by a new picture; it is never repainted. Removing "the screws" became removing a plate (2026-12-13).
- Before an earlier deliverable is passed on (another session, the client), check its frames against today's product
  facts: two films from before the latch facts and the real logo were nearly handed over as they were (2026-12-13).
  Do it shot by shot from a contact sheet of the whole film, with a written line per shot (faces that show, lid and
  latch share of the front against the real photo, logo surface in view), and write "every shot" only from that list:
  four older shots of a film stayed wrong under a caption that said all were fixed (2026-12-13).
- A still put into a film by hand gets its product marked before a camera move, and the first and last frames are
  checked for the product running off the edge: a pull-back began with the box cut at both sides (2026-12-13).
- To measure a product's proportions in a picture, use a real part as the ruler (a latch's width and height against
  the box's, read off a real front-on photo): angles estimated from edges were 10% off under a close camera.
- A product the picture cuts off is rebuilt whole before anything is placed on it: its real size, a camera fitted to
  parts that show (a latch, an edge, a seam), the whole outline drawn around the frame and checked against the picture.
  Every edge that shows is fitted, the far ones too: a back edge left out of the fit sat 58 px off and was passed as
  "about right" until the owner drew it. An edge between two surfaces of the same brightness is found by colour.
  A generated picture's edges may not agree with any one real box: fit the edges of the face you will work on, and when
  showing the outline name each edge left out and how far off it is, before the owner finds it.
  Then ask what the real thing would show from there: a logo was laid twice in the middle of a visible strip of lid
  whose real middle lay off to one side, seen so edge-on that the letters could not be read at all (2026-12-13).
- Before a film goes out, cut the same part (a latch, a logo, a lid edge) out of every shot and put the crops side by
  side at one size: a part that is bright chrome in one shot and near black in the next reads as two products, and no
  shot-by-shot look shows it. And judge each shot at the size it will be watched (a phone, full screen): stitches
  passed as "barely visible" were plain there, and a logo true to its angle read as a smudge (2026-12-13).
- Before showing a clip, watch its frames for physics: a held or dropped object (stays in the fingers until set
  down, never floats or sticks), hands (enter and leave from the edge, never appear or vanish), hardware moving
  the way the product facts say. The motion check only finds glitches; never call a clip passed from it alone.
- Never switch a picture the user chose to another one unless they say so. Recommend, then wait.
- A choice the owner has made stays made. A review by anyone else (another session, a reviewer, a client's note) that
  asks for the opposite, or for something new that is a matter of taste (wording on a card, a logo in or out of a
  shot), is shown to the owner with a recommendation before it is done; only plain faults (a part that differs
  between shots, a line the product doesn't have) are fixed straight away. A logo the owner had kept was taken out,
  and a line of text was put on a closing card, on a second reviewer's word; the owner undid both (2026-12-13/14).
- A picture that stands for something a heading names shows that thing, and the words beside it describe what is drawn.
  When a brief allows two things ("a box or a pouch"), the heading decides ("Typical Faraday box" means a box). Before
  drawing a stand-in for "the typical one", ask the owner what the typical one looks like or look at what is on sale;
  don't draw it from imagination. Draw the kind, never one maker's product. A comparison chart drew a flat pouch under
  "Typical Faraday box", then a blank box nobody would recognise; the owner had to show a real one (2026-12-14).
- A picture with words on it is judged at the size it will be seen, beside what it competes with: a listing image at
  about 400 px wide, next to the category leader's. One bold headline, few labels, dark and medium-weight. A change
  of look goes to the owner on one image first, before and after, with both shown at thumbnail size; offer a middle
  option when the change is large. A set made in a thin, pale look came back as "too quiet, hard to read on a phone"
  (2026-12-14).
- A picture that something will be laid over (a store's text card, a caption band) is placed from where that overlay
  really sits: the platform's own preview or its published spec, never a guess, and not called final before it has
  been seen under the overlay. A generator does not reliably follow placement written in words: give it a rough
  layout picture (the product cut out and set where it must stand) as a reference. A Brand Story background asked for
  the box in the right third came back with it from 47% of the width; it was passed on, and Amazon's preview put the
  text card over the box, which sat between about 32% and 57% (2026-12-16).

## Credits and money
- Before any paid run (Runway credits, Claude review), state why it is worth doing (what it proves or
  produces, and what happens if it is skipped), the exact cost, and get the user's OK.
- A price Runway doesn't publish is unknown, not estimated: say so, give the measured price if one is in
  `app/config.py` (`MEASURED_CREDITS`), and only spend after the user accepts an unknown cost. A guess of
  "2-5 credits, at most 10" for voice design was really 50 (2026-12-08). Record every newly measured price there.
- Run a cheap short test before a long or expensive job.
- Before any paid generation, read the exact prompts it will send (free: `/api/experiments/preview`, or build them
  with the recipe's prompt function) and run `app.promptlint.check` on each; send only when they are clean. A car
  showed up in 4 of 6 paid mug pictures from shared sentences ("polished car paint", "(a car door, a phone)") that
  could have been read first, and the second run still had a "never turns matte" sentence on a matte mug (2026-12-11).
  Shared prompt text (default looks, guards, step and shot templates) names no objects: a word invites the thing.
  Look at the reference pictures it will send as well as the words: a drawn product picture gives drawn-looking
  results whatever the prompt says (two mug experiments, 84 credits, 2026-12-12). And read each sentence asking "does
  this product have that?": a lesson learned on one product is switched on only by what another product really has.
- Check a rendered video's duration before sending it.

## Data
- No company data (real amounts, account IDs, client material, staff details) in this repository;
  prototypes use dummy data. Real company builds happen in the company's own environment.
- Private files (photos of the child, product photos, passports, bank statements) stay out of git.
