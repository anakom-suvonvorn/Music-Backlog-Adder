// The words for experiments.html: every network recipe and every story, in plain language (owner,
// 2026-12-03: no code names, say what a thing is). NO NUMBERS here: every score is looked up in
// GUIDE.experiments (generated from the result files by scripts/build_guide_data.py) by
// experiments-page.js. `grid` = the recipe's key in data/detector/phase2/combo_*.json; `runs` = its
// training runs (folders in data/detector/phase1/).
window.EXP = (function () {
  const R = [
    // ------------------------------------------------------------ the starting point
    { k: "app", grid: "base", runs: ["base", "noise", "base-seed3"], round: 0,
      name: "The November network (live until 4 Dec)",
      desc: "How the network the app ran from 5 November to 4 December was trained: made-up clips from pieces of single-song videos (a piece may contain talk), no real pauses, the old rule at pauses, 96 numbers per moment, sees ±16 s." },
    // ------------------------------------------------------------ first round, 1-2 Dec
    { k: "short", grid: "short-pieces", runs: ["v1-short"], round: 1,
      name: "Very short and rapid-fire made-up pieces",
      desc: "The November network, but made-up clips use pieces as short as 1 s, and 15% of multi-song clips are rapid-fire runs of 6–20 tiny pieces (0.8–3 s)." },
    { k: "rapid", grid: "rapid-only", runs: ["v1b-rapid"], round: 1,
      name: "Rapid-fire pieces only",
      desc: "The November network plus only the rapid-fire clips (normal piece lengths otherwise), to tell which half of the previous test did the damage." },
    { k: "clean", grid: "v2", runs: ["v2-gaps", "v2-seed2", "v2-seed3"], round: 1,
      name: "Clean pieces + real pauses",
      desc: "Made-up clips avoid the talk and silence inside their source pieces (clean pieces), and real talk/silence stretches cut from your marked videos are glued in between and around songs (real pauses). Still the old rule at pauses." },
    { k: "inside", grid: "inside", runs: ["v3-inside"], round: 1,
      name: "Clean pieces + real pauses + inside rule",
      desc: "As above, with the inside rule: only song changes inside continuous music are marked; edges of pauses are taught as \"not a change\"." },
    { k: "inside_nm", grid: "inside+nomusic", runs: ["v4-nomusic", "v4-seed2", "v4-seed3"], round: 1,
      name: "… + inside rule + no-music output",
      desc: "Clean pieces + real pauses + inside rule, plus a third output: \"no music here?\" every quarter second." },
    { k: "inside_fp", grid: "inside+id", runs: ["v5-identity"], round: 1,
      name: "… + inside rule + no-music + shared fingerprint (strong) + per-crop labels",
      desc: "The previous network plus a fingerprint output sharing all the layers (lesson weight 0.3), and \"is this 60-s crop multi-song\" taken from your marks inside the crop rather than the whole video." },
    { k: "inside_fp05", grid: "inside+id05", runs: ["v5a-id05"], round: 1,
      name: "… + shared fingerprint (weak)",
      desc: "Inside rule + no-music output + the shared fingerprint at a much smaller lesson weight (0.05), without the per-crop labels." },
    { k: "inside_crop", grid: "inside+crop", runs: ["v5b-crop"], round: 1,
      name: "… + per-crop labels only",
      desc: "Inside rule + no-music output + the per-crop \"multi-song\" labels, no fingerprint." },
    { k: "inside_valve", grid: "inside+id-detach", runs: ["v5c-detach"], round: 1,
      name: "… + shared fingerprint behind a one-way valve",
      desc: "Inside rule + no-music output + a fingerprint with 2 layers of its own that reads the shared layers through a one-way valve (its lesson can't change them)." },
    { k: "divider_fp", grid: "divider+id", runs: ["v6-divider"], round: 1,
      name: "Divider rule + no-music + shared fingerprint (strong) + per-crop labels",
      desc: "Clean pieces + real pauses + your divider rule + no-music output + shared fingerprint (0.3) + per-crop labels." },
    { k: "divider_fp05", grid: "divider+id05", runs: ["v6a-divider-id05"], round: 1,
      name: "Divider rule + no-music + shared fingerprint (weak)",
      desc: "Clean pieces + real pauses + your divider rule + no-music output + shared fingerprint at weight 0.05." },
    { k: "divider", grid: "divider", runs: ["v4d-divider", "v4d-seed2", "v4d-seed3"], round: 1,
      name: "Clean pieces + real pauses + no-music output + divider rule",
      desc: "Your divider rule (every pause edge is marked, and the no-music output says which side is music), with clean pieces, real pauses and the no-music output. No fingerprint." },
    // ------------------------------------------------------------ bigger, 2 Dec
    { k: "wide", grid: "w160", runs: ["cap-w160-s0", "cap-w160-s10", "cap-w160-s20"], round: 2,
      name: "The November network, wider (160)",
      desc: "Exactly the app's recipe, but 160 numbers per moment instead of 96 (about twice the learned numbers)." },
    { k: "big", grid: "big", runs: ["cap-big-s0", "cap-big-s10", "cap-big-s20"], round: 2,
      name: "The November network, wider + extra encoder layers + two-step projection",
      desc: "160 wide, 2 extra pattern layers in every encoder block, and the projection done in two steps (256 → 256 → 160). Your three size ideas at once." },
    // ------------------------------------------------------------ combining, 2-3 Dec
    { k: "divider_wide", grid: "divider+w160", runs: ["v4dw-s0", "v4dw-s10", "v4dw-s20"], round: 3,
      name: "Divider network, wider (160)",
      desc: "The three kept items together: clean pieces + real pauses + no-music output + divider rule, 160 wide." },
    { k: "clean_wide", grid: "v2+w160", runs: ["v2w-s0", "v2w-s10", "v2w-s20"], round: 3,
      name: "Clean pieces + real pauses, wider (160)",
      desc: "Clean pieces + real pauses (old rule), 160 numbers per moment." },
    { k: "clean_nm", grid: "v2+nomusic", runs: ["v2n-s0", "v2n-s10", "v2n-s20"], round: 3,
      name: "Clean pieces + real pauses + no-music output (old rule)",
      desc: "Does the no-music output help without changing the rule at pauses? Clean pieces + real pauses + no-music output, old rule." },
    // ------------------------------------------------------------ your labelling ideas, 3 Dec
    { k: "ctx", grid: "v2+ctx6", runs: ["v2c6-s0", "v2c6-s10", "v2c6-s20"], round: 4,
      name: "Clean pieces + real pauses + longer context (±32 s)",
      desc: "Your idea 3: a 6th time layer, so every moment sees ±32 s instead of ±16 s." },
    { k: "sec", grid: "v2+sections", runs: ["v2s-s0", "v2s-s10", "v2s-s20"], round: 4,
      name: "Clean pieces + real pauses + your marked sections as pieces",
      desc: "Your idea 5: 30% of the made-up clips' pieces are taken from the song sections you marked (in multi- and single-song videos), trimmed 0.5 s at each end. Sections of a video being scored are never used to train the network that scores it." },
    { k: "best", grid: "v2+ctx6+sections", runs: ["v2cs-s0", "v2cs-s10", "v2cs-s20"], round: 4,
      name: "Clean pieces + real pauses + longer context + your sections",
      desc: "Your ideas 3 and 5 together, on clean pieces + real pauses (old rule at pauses, no no-music output)." },
    { k: "best_nm", grid: "v2+ctx6+sections+nomusic", runs: ["v2csn-s0", "v2csn-s10", "v2csn-s20"], round: 4,
      name: "… longer context + your sections + no-music output (old rule)",
      desc: "The previous network plus the no-music output, keeping the old rule at pauses." },
    { k: "fp_tv", grid: "divider+id-tcn", runs: ["v6t-s0", "v6t-s10", "v6t-s20"], round: 4,
      name: "Divider network + fingerprint with its own time layers, one-way valve",
      desc: "Your idea 4, step 1: the fingerprint branches off after the shared projection into its own time layers, behind a one-way valve." },
    { k: "fp_tj", grid: "divider+id-tcn-joint", runs: ["v6tj-s0", "v6tj-s10", "v6tj-s20"], round: 4,
      name: "Divider network + fingerprint with its own time layers, trained together",
      desc: "Step 2: the same wiring without the valve, so the fingerprint's lesson also trains the shared encoder and projection (weight 0.3)." },
    { k: "fp_pv", grid: "divider+id-proj", runs: ["v6p-s0", "v6p-s10", "v6p-s20"], round: 4,
      name: "Divider network + fingerprint with its own projection and time layers, one-way valve",
      desc: "Step 3: the fingerprint branches off right after the encoder, with its own projection and its own time layers, behind a one-way valve." },
    // ------------------------------------------------------------ your notes, 3-4 Dec
    { k: "best_div", grid: "v2+ctx6+sections+divider", runs: ["v2csd-s0", "v2csd-s10", "v2csd-s20"], round: 5,
      name: "… longer context + your sections + no-music output + divider rule",
      desc: "The best network so far, plus the no-music output and your divider rule (the divider rule needs the no-music output to work). Never tried before 4 December." },
    { k: "fp_pj", grid: "divider+id-proj-joint", runs: ["v6pj-s0", "v6pj-s10", "v6pj-s20"], round: 5,
      name: "Divider network + fingerprint with its own projection and time layers, trained together",
      desc: "Your idea 4, the step that was skipped: own projection + own time layers, without the valve (its lesson also trains the shared encoder)." },
  ];
  const ROUNDS = ["Starting point", "First round: new training clips, rules and outputs (1–2 Dec)", "Bigger networks (2 Dec)",
    "Combining what was kept (2–3 Dec)", "Your labelling ideas (3 Dec)", "Your notes (3–4 Dec)"];

  // Input groups of the final formula. Order = the letters' order in the result files.
  const GROUPS = [
    { g: "B", name: "16 basic inputs", n: 16, always: true, items: [
      ["Multi-song score", "the network's multi-song output for the highest-scoring 60-s piece of the video"],
      ["Chance at least one song change", "from the song-change curve's peaks of 0.15+: 1 − (1 − p₁)(1 − p₂)…"],
      ["Strong peaks", "how many song-change peaks are above 0.5 (counted up to 12)"],
      ["Sound change: highest", "a simple measure, no learning: how different the sound is before and after each moment; its highest value"],
      ["Sound change: high level", "the same measure's 95th percentile"],
      ["Sound change: peaks", "how many clear peaks the measure has (up to 12)"],
      ["Sound change: peaks per 30 s", "the same, per 30 seconds"],
      ["Length (sound-change part)", "the video's length on a log scale"],
      ["Caption: numbered lines", "lines starting \"1.\", \"2)\" …"],
      ["Caption: timestamps", "things like 2:31"],
      ["Caption: \"top N\"", "\"top 10\", \"my 5\", \"20 songs\""],
      ["Caption: playlist words", "songs, playlist, mashup, compilation, ranking … (also Thai and Japanese words)"],
      ["Caption: lines", "how many lines the caption has"],
      ["Caption: length", "how long the caption is"],
      ["Caption: dash lines", "lines like \"Artist – Song\""],
      ["Caption: @handles", "how many @mentions"]] },
    { g: "C", name: "Per-minute scores", n: 3, items: [
      ["Weighted per-minute score", "every 60-s piece's multi-song score, best counts 1, next 0.6, then 0.36 …"],
      ["Average per-minute score", "the plain average"], ["Number of pieces", "how many 60-s pieces (log)"]] },
    { g: "T", name: "Caption model", n: 1, items: [["Caption sounds multi-song", "the caption model's output (see the side models below)"]] },
    { g: "N", name: "No-music amount", n: 3, items: [
      ["Share without music", "share of the video's seconds with no music"], ["Music stretches", "how many separate stretches of music (up to 6)"],
      ["Longest music stretch", "the longest stretch's share of the video"]] },
    { g: "G", name: "Pause inputs", n: 9, items: [
      ["Changes inside music", "song-change peaks with music on both sides"], ["Their strength", ""], ["Music starts", "peaks where music starts"],
      ["Their strength", ""], ["Music stops", "peaks where music stops"], ["Their strength", ""],
      ["Pauses between music", "pauses with music on both sides"], ["Change across a pause", "does the sound before and after a pause differ"],
      ["Share without music", ""]] },
    { g: "L", name: "Length", n: 4, items: [
      ["Video length", "log of the length in seconds"], ["2nd strongest peak", "height of the song-change curve's 2nd highest peak"],
      ["3rd strongest peak", "height of the 3rd"], ["Strong peaks per minute", "peaks above 0.5, per minute"]] },
    { g: "K", name: "Link source", n: 3, items: [
      ["Is a YouTube video", "1 or 0"], ["Is a YouTube short", "1 or 0"], ["Is an Instagram post", "1 or 0 (an Instagram reel = all three 0)"]] },
  ];
  const GNAME = Object.fromEntries(GROUPS.map((g) => [g.g, g.name]));
  // "BTL" -> "caption model + length" (the 16 basic inputs are in every row, so they're left out unless alone).
  function inputsWords(s) {
    const rest = [...s].filter((c) => c !== "B").map((c) => GNAME[c].toLowerCase());
    return rest.length ? rest.join(" + ") : "16 basic only";
  }

  const DICT = [
    ["The November network", "The network the app ran from 5 November until 4 December 2026, and the reference every test here is compared with.", "Last year's model of a car, kept on the lot to compare the new one against."],
    ["The live model", "What the app uses right now. Since 4 December: the best network's recipe, trained on all 525 of your labels, with the small neural net as the final formula.", "The car actually in your driveway."],
    ["Score (average precision)", "How tightly the real multi-song videos are packed at the top when all labelled videos are sorted by the detector's number. 1.0 = perfect; about 0.20 = random.", "A teacher sorting exam papers by predicted grade, checked against the real grades."],
    ["Held out", "Scored by a model that never learned from that video.", "Grading a student on questions they haven't seen."],
    ["Training run", "One complete training of a network recipe (5 versions, one per group of videos left out). The same recipe trained again with other dice is another training run.", "Baking the same recipe on a different day."],
    ["Re-split", "Splitting your videos into 5 groups again, at random, and redoing the final formula's held-out scoring.", "Shuffling the deck before dealing again."],
    ["Network", "The big neural network that listens to the audio and draws curves.", "The ears."],
    ["Final formula", "The small model that reads a few dozen numbers about a video and decides multi-song or not.", "The judge reading the ears' notes."],
    ["Simple formula", "Multiply every input by a learned weight, add up, squeeze into 0–1 (logistic regression).", "A weighted checklist."],
    ["Small neural net (MLP)", "Inputs go into one or more hidden layers of units, each mixing all inputs of the layer before; can learn \"this matters only when that is low\".", "A committee where each member weighs the inputs differently, and the chair weighs the members."],
    ["Hidden layer / unit", "One column of a neural net's units; a unit = one learned mix of the layer before, then \"keep it if positive\".", "One committee member."],
    ["Penalty", "A cost during learning for every large weight, so the formula relies on broad patterns rather than quirks of a few videos.", "A rule that no single witness can swing the verdict alone."],
    ["Overfitting", "Learning quirks of the training examples that don't hold on new ones.", "Memorising the practice test's answers."],
    ["Boosted trees / random forest", "Many small yes/no question trees: boosted = each fixes the last ones' mistakes; forest = each learns from a random part of the data, then they vote.", "20 questions, played by a crowd."],
    ["Encoder", "The network's first part: layers of small pattern detectors over the sound picture, shrinking it step by step.", "Eyes that first see edges, then shapes, then objects."],
    ["Projection", "Squeezes everything the encoder found at one moment into a list of 96 (or 160) numbers.", "A summary line per moment."],
    ["Time layers", "Layers that let each moment compare itself with moments up to ±16 s (or ±32 s) away.", "Looking back and ahead before deciding."],
    ["Head / output", "A small last layer that turns the shared description into one kind of answer (song change, multi-song, no music, fingerprint).", "Different questions asked about the same notes."],
    ["Fingerprint", "32 numbers per moment that should be the same for the same song.", "A song's face, to recognise it after a pause."],
    ["One-way valve", "Lets a head read the shared parts but stops its lesson from changing them. Everything still trains together from scratch.", "Listening to a meeting without a vote."],
    ["Made-up clips", "Training clips built by cutting pieces of single-song videos together, so every song change is known exactly.", "Practice tests we write ourselves."],
    ["Clean pieces", "Made-up clips avoid the talk/silence inside their source pieces.", "Not hiding a commercial inside a practice song."],
    ["Real pauses", "Real talk and silence stretches from your marked videos glued into made-up clips.", "Practice tests that include real interruptions."],
    ["Rule at pauses", "Where the \"a song changes here\" marks go when talk or silence is between songs: old rule, inside rule, or your divider rule.", "The marking scheme."],
    ["Weak labels", "Links the app resolved: 2+ songs kept = multi, 1 = single. Not checked by hand, so they count 0.3 each.", "Hearsay: useful, but weighed lightly."],
    ["Sentence model", "A ready-made language model that turns a text into 384 numbers capturing its meaning.", "A translator into a universal meaning-code."],
    ["Fair pick (nested check)", "Choosing a formula's shape using only the training videos, then scoring on held-out ones, so the choice itself can't peek.", "Choosing the team before seeing the match."],
  ];
  return { R, ROUNDS, GROUPS, GNAME, inputsWords, DICT };
})();
