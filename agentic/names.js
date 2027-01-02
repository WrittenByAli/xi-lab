// Finding players by the names people type: in an action's arguments, and in a message.

const plain = (name) =>
  String(name || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();

/** Whether two words differ only as spellings of one name do: Sooryavanshi, Suryavanshi. */
function near(a, b) {
  const shorter = Math.min(a.length, b.length);
  const most = shorter >= 6 ? 2 : shorter >= 4 ? 1 : 0;
  if (a[0] !== b[0] || Math.abs(a.length - b.length) > most) return false;
  let row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const next = [i];
    for (let j = 1; j <= b.length; j++) {
      next[j] = Math.min(next[j - 1] + 1, row[j] + 1, row[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    row = next;
  }
  return row[b.length] <= most;
}

/**
 * The players a name may stand for. The first of these that finds anyone:
 * the same name; each word is in the player's name ("Gill"); the player's whole name is in
 * it ("Mohammad Wasim Jr"); a scorecard name with the same surname and first initial
 * ("Jasprit Bumrah" for "JJ Bumrah"); the same name spelt another way.
 */
export function namesMatching(name, players) {
  const wanted = plain(name);
  if (!wanted) return [];
  const words = wanted.split(" ");
  const own = new Map(players.map((p) => [p, plain(p.name).split(" ")]));
  const rules = [
    (p) => plain(p.name) === wanted || plain(p.player_id) === wanted,
    (p) => words.every((w) => own.get(p).includes(w)),
    (p) => own.get(p).length > 1 && own.get(p).every((w) => words.includes(w)),
    (p) =>
      words.length > 1 &&
      /^[A-Z]{1,5} /.test(p.name) &&
      own.get(p).at(-1) === words.at(-1) &&
      own.get(p)[0].includes(words[0][0]),
    (p) =>
      words.length === 1
        ? own.get(p).some((w) => near(w, wanted))
        : own.get(p).length === words.length && own.get(p).every((w, i) => near(w, words[i])),
  ];
  for (const rule of rules) {
    const matches = players.filter(rule);
    if (matches.length) return matches;
  }
  return [];
}

// Words of a message that are not part of a player's name.
const ORDINARY = new Set(
  ("a about above after again against ahead all also an and any anyone are arent as ask at available away b bat bats batsman " +
    "batter batters batting be beat because been before being bench best better between bowl bowler bowlers bowling " +
    "bring but by call can cant captain case chance choose come compare could couldnt cricket did didnt do does doesnt dont " +
    "down drop dropped even ever everyone explain find fit for forecast form from game get give go going good got had has " +
    "hasnt have he hello her here hey hi higher him his how i if in include included injured instead into is isnt it its " +
    "just keep keeper keeping know last leave left let like line lineup look lower make makes many match matches may me men " +
    "miss missed missing more most much my need never no not now of off ok on one only open opener openers opening opens or " +
    "order other our out over overs page pick picked picks pitch place play played player players playing please " +
    "position publish put rate rated rather rating really replace rest right role same say seam second select selected " +
    "selection she should shouldnt show side so some spin squad start still strong such swap t20 t20i take team tell test than thank " +
    "thanks that the their them then there these they thing think third this those to today too top toss track try unlucky up " +
    "us use v versus very vs wait want was wasnt we well were what whats when where whereabouts which who whom whos why wicket " +
    "wicketkeeper will win wins with without wont would wouldnt xi xilab yes you your").split(" "),
);
/** Small words inside a name: Quinton de Kock, Rassie van der Dussen. */
const INSIDE = new Set(["al", "bin", "da", "de", "der", "di", "el", "ul", "van", "von"]);
/** In a message without capital letters, a name that fits nobody is believed only after these. */
const LEADS_TO_A_NAME = new Set(["is", "isnt", "was", "wasnt", "not", "no", "about"]);

/**
 * The players a message names.
 *
 * :param message: What the visitor wrote.
 * :param players: Everyone it may mean.
 * :return: {found: [player], unclear: [[name, [player, ...]]], unknown: [name]}, where
 *   unknown holds what reads like a name but fits none of the players, teams included.
 */
export function namedIn(message, players) {
  const found = new Set();
  const unclear = new Map();
  const unknown = new Set();
  const cased = /\p{Ll}[^.?!]*\s\p{Lu}/u.test(message);

  const settle = (name, matches) => void (matches.length === 1 ? found.add(matches[0]) : unclear.set(name, matches));
  /** Read one run of words that may hold names, and the ordinary word before it. */
  const read = (run, before) => {
    let named = false;
    for (let i = 0; i < run.length; ) {
      let size = Math.min(4, run.length - i);
      for (; size > 1; size--) {
        const name = run.slice(i, i + size).join(" ");
        const matches = namesMatching(name, players);
        if (!matches.length) continue;
        settle(name, matches);
        named = true;
        break;
      }
      i += size;
    }
    if (named) return;
    // One word of a longer name proves nothing: Rohit Sharma is not Abhishek Sharma.
    const alone = run.length === 1 && run[0].length > 2 ? players.filter((p) => plain(p.name).split(" ").includes(plain(run[0]))) : [];
    if (alone.length) return settle(run[0], alone);
    // A capital says little at the start of a sentence: "Unluckiest player?" names nobody.
    if (cased && run.some((word) => /\p{Lu}\p{Ll}{2}/u.test(word)) && (before || run.length > 1)) unknown.add(run.join(" "));
    if (!cased && LEADS_TO_A_NAME.has(before)) unknown.add(run.map((w) => w[0].toUpperCase() + w.slice(1).toLowerCase()).join(" "));
  };

  for (const clause of message.replace(/['’]s(?!\p{L})/gu, ",").split(/[,;:()"“”/]|[.?!](?=\s|$)/)) {
    let run = [];
    let before = "";
    for (const word of [...clause.trim().split(/\s+/), ""]) {
      const key = plain(word.replace(/['’]/g, "")).replace(/ /g, "");
      const inside = INSIDE.has(key);
      if (key && (inside ? run.length : !ORDINARY.has(key) && (!cased || /^\p{Lu}/u.test(word)))) {
        run.push(word);
        continue;
      }
      if (run.length) read(run, before);
      run = [];
      before = key;
    }
  }
  return { found: [...found], unclear: [...unclear], unknown: [...unknown] };
}
