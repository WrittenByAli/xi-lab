// What the page can say by itself about its own actions' results. site.js gives these
// functions to the runtime as engine.siteAnswers (runtime/engine.js).
//
// Each result that answers a question carries a `summary`: the answer in words, made in code
// from the numbers the page shows. The agents quote it. With it the page can also
// - answer a simple request at once (direct). Otherwise another model call would only reword
//   the summary, and every visitor without a key shares one small free allowance;
// - add a result that the model left out of its answer (complete);
// - answer when the model fails, or is too slow, after the work is done (fromResults).
// It also tells which figures in an answer a model made up (check in site-actions.js).

/** Actions that each replace the XI or match on the page, so only the last one still holds. */
const REPLACES = ["choose_match", "pick_xi", "apply_swap"];
/** What an XI on the page leads to next. */
const INVITE = "Ask who missed out to hear the challenger's case.";

/** One result in the page's words, or "" when it cannot answer by itself. */
function spoken({ name, result }) {
  if (!result?.summary) return "";
  return name === "pick_xi" || name === "apply_swap" ? `${result.summary}\n\n${INVITE}` : result.summary;
}

/** The results that still hold: an XI or match replaced later in the turn is gone. */
function current(results) {
  const last = results.findLast((r) => REPLACES.includes(r.name));
  return results.filter((r) => !REPLACES.includes(r.name) || r === last);
}

/**
 * Sum up what the page's actions returned in one turn.
 *
 * :param results: The actions that succeeded, oldest first: [{name, result}].
 * :param error: Why the agents stopped, or undefined when only asking whether there is a
 *   summary.
 * :return: Markdown, or "" when no result can answer by itself.
 */
export function fromResults(results, error) {
  const words = [...new Set(current(results).map(spoken).filter(Boolean))];
  if (!words.length) return "";
  if (error) {
    words.push(
      error.name === "TimeoutError"
        ? "*Your AI model was too slow to write this up, so this is the page's own summary.*"
        : `*The AI model stopped before it could write this up, so this is the page's own summary. ${error.message}*`,
    );
  }
  return words.join("\n\n");
}

// ── Adding what the model left out ────────────────────────────────────────────────────────

/** The sentences of one line of an answer. */
const sentences = (line) => line.split(/(?<=[.!?]\**)\s+(?=[\p{Lu}*])/u);

/** The figures in a text: percentages and decimals, without "95%", which only names a range. */
function figures(text) {
  const found = text.replace(/[\s\u00a0\u202f]+(?=%)/g, "").match(/\d+(?:\.\d+)?%|\d+\.\d+/g) || [];
  return found.filter((f) => f !== "95%");
}

/** Whether an answer already says what a sentence of a summary says. */
function says(text, sentence) {
  if (/too close/i.test(sentence)) return /too close/i.test(text);
  const wanted = figures(sentence);
  return !wanted.length || wanted.some((f) => figures(text).includes(f));
}

/**
 * Add each key result that an answer left out. A small model dropped the simulation from
 * "Who missed out?", and the reason two forecasts of one match differ.
 *
 * :param text: The model's answer.
 * :param results: As for fromResults().
 * :return: The answer, with the missing sentences in the page's words at its end.
 */
export function complete(text, results) {
  const missing = [];
  for (const { name, result } of current(results)) {
    if (!result?.summary) continue;
    // A swap test or a comparison is one statement. The others are checked by sentence.
    const facts = ["test_swap", "compare_players"].includes(name)
      ? [result.summary]
      : result.summary.split(/\n+/).flatMap(sentences);
    missing.push(...facts.filter((fact) => !says(text, fact)));
  }
  return missing.length ? `${text.trim()}\n\n${missing.join(" ")}` : text;
}

// ── Finding what a model made up ──────────────────────────────────────────────────────────

/** Every number in a text, without its sign. A comma groups thousands or marks decimals. */
function numbersIn(text) {
  const plain = text.replace(/(\d),(?=\d{3}(?!\d))/g, "$1").replace(/(\d),(?=\d{1,2}(?!\d))/g, "$1.");
  return plain.match(/(?<![\p{L}\d.])\d+(?:\.\d+)?/gu) || [];
}

/** Numbers that claim nothing: counts of players or overs, formats, years, a range's 95%. */
const ORDINARY = /^(?:1?\d|20|50|95|100|(?:19|20)\d\d)$/;

/**
 * The figures in an answer that are in nothing the model was given. Asked to compare two
 * players, a small model called no action and wrote ratings of its own.
 *
 * :param text: The answer, or a part of it.
 * :param given: All that the model was given, as one text.
 * :return: The figures as written. A rounded figure counts as given.
 */
export function invented(text, given) {
  const known = numbersIn(given).map(Number);
  const isGiven = (n) => known.some((k) => Math.abs(k - n) <= 0.5 / 10 ** (n.split(".")[1]?.length || 0) + 1e-9);
  return [...new Set(numbersIn(text))].filter((n) => !ORDINARY.test(n) && !isGiven(n));
}

/** An answer without the sentences that hold such figures. */
export function withoutInvented(text, given) {
  const kept = text.split("\n").map((line) => sentences(line).filter((s) => !invented(s, given).length).join(" "));
  return kept.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

// ── Answering a simple request at once ────────────────────────────────────────────────────

const NAME = String.raw`([\p{L}][\p{L}.'’& -]*?)`;
const VERSUS = String.raw`(?:against|v|vs\.?|versus|to play)`;
const CONDITIONS = String.raw`(?:,? on an? (spin|seam|batting|bowling)[- ]friendly (?:pitch|track|wicket|surface))?(?:,? (batting|bowling) first)?`;
/** A pattern for a whole request, so that one which asks for anything more does not match. */
const asks = (source) => new RegExp(`^\\s*(?:please |can you |could you )?${source}\\s*[.?!]*\\s*$`, "iu");
const same = (a, b) => a.trim().toLowerCase() === String(b).toLowerCase();
const PICK = String.raw`(?:pick|choose|select|build|show me|give me)`;

const pairIs = (m, r) => (same(m[1], r.team) && same(m[2], r.opponent)) || (same(m[1], r.opponent) && same(m[2], r.team));
/** Both players, by the last word of the name the visitor gave. */
const playersIn = (m, r) => [m[1], m[2]].every((n) => r.summary.toLowerCase().includes(n.trim().split(/\s+/).at(-1).toLowerCase()));
const isPick = ([, team, opponent, pitch, toss], r) =>
  (same(team, r.team) || (!opponent && /^(?:the|an?|my|our)$/i.test(team)))
  && (!opponent || same(opponent, r.opponent))
  && (!pitch || r.pitch === `${pitch.toLowerCase()}_friendly`)
  && (!toss || r.toss === (/^bat/i.test(toss) ? "bat" : "bowl"));
const always = () => true;

/** action -> the requests its summary answers in full: [pattern, whether the result fits]. */
const SIMPLE = {
  pick_xi: [
    [asks(`${PICK} ${NAME}(?:['’]s?)? (?:best |strongest |t20 )*xi(?: ${VERSUS} ${NAME})?${CONDITIONS}`), isPick],
    [asks(`${PICK} (?:an?|the) (?:best )?xi for ${NAME} ${VERSUS} ${NAME}${CONDITIONS}`), isPick],
  ],
  forecast_match: [
    [asks(String.raw`(?:who(?:['’]s| is| will| would)?(?: going to| gonna| likely to)? wins?(?: in| between)?|forecast|predict)[,:]? ${NAME} (?:${VERSUS}|or|and) ${NAME}(?:,? and is it a firm call)?`), pairIs],
    [asks(String.raw`(?:will|can|would) ${NAME} (?:beat|defeat) ${NAME}`), pairIs],
  ],
  compare_players: [
    [asks(`is ${NAME} (?:a )?better(?: player| batter| bowler)? than ${NAME}`), playersIn],
    [asks(`why is ${NAME} (?:picked |rated )?(?:ahead of|above|over) ${NAME}`), playersIn],
    [asks(String.raw`who(?:['’]s| is) better[,:]? ${NAME} or ${NAME}`), playersIn],
    [asks(`compare ${NAME} (?:and|with|to|${VERSUS}) ${NAME}`), playersIn],
  ],
  test_swap: [[asks(`(?:test|try)(?: swapping| bringing in| playing)? ${NAME} (?:for|in for|instead of|in place of) ${NAME}`), playersIn]],
  apply_swap: [[asks("(?:make|apply|do) (?:that|the|this) (?:swap|change)"), always]],
  publish_xi: [[asks("publish (?:this|the|that|my|our) xi"), always]],
  get_model_record: [[asks("how (?:accurate|reliable|good) (?:is|are) (?:your|this|that|these|those|the) (?:match )?(?:forecasts?|predictions?|models?|win chances?)"), always]],
  get_public_log: [[asks("show (?:me )?the (?:latest|newest|last) published xis?"), always]],
};

/**
 * Read a simple request.
 *
 * :return: {action, names}: the action that answers it, and the teams or players in it.
 *   null when the message is not one of the simple requests.
 */
export function simpleRequest(message) {
  for (const [action, forms] of Object.entries(SIMPLE)) {
    for (const [pattern] of forms) {
      const match = pattern.exec(message);
      if (match) return { action, names: match.slice(1, 3).filter(Boolean) };
    }
  }
  return null;
}

/** What the challenger answers by itself, unless the visitor asked for something else too. */
const CHALLENGE = /^\s*(?:who|why|which|what|test|argue|make the case|ask the challenger)\b/i;
const AND_MORE = /\b(?:publish|forecast|wins?|winner|apply|compare|pick|bet|make (?:the|that|this) (?:swap|change)|order|lower|higher|opens?|opening)\b|\d{4}/i;

/**
 * Answer from one step's results, when they are all that the visitor asked for. The
 * challenger's own part ends the same way: it makes its case with the test, and the page
 * adds the two players' ratings and the result.
 *
 * :param agent: The agent whose step it was.
 * :param request: The visitor's message.
 * :param results: What this site's actions returned in the step: [{name, result}].
 * :param replies: What the front agent's own tool calls gave back: [{name, content, error}].
 * :return: Markdown, or "" to let the model go on.
 */
export function direct({ agent, request, results, replies }) {
  const [reply] = replies;
  const last = results.at(-1);
  if (replies.length !== 1 || reply.error || !last?.result?.summary) return "";
  const challenged = last.name === "test_swap" && CHALLENGE.test(request) && !AND_MORE.test(request);
  // In its own words after a test, a small model said that the one in the XI missed out.
  if (agent === "challenger" || (challenged && reply.name === "website_test_swap")) return caseFor(last.result);
  if (reply.name === "challenger") {
    const said = wordsOf(reply.content);
    if (!challenged || !said) return "";
    return complete(said.startsWith("**The case for") ? said : `**The challenger's case.** ${said}`, [last]);
  }
  if (reply.name !== `website_${last.name}` || results.length !== 1) return "";
  const fits = (SIMPLE[last.name] || []).some(([pattern, check]) => {
    const match = pattern.exec(request);
    return match && check(match, last.result);
  });
  return fits ? spoken(last) : "";
}

/** A tested swap in words: the challenger's argument, the two players' ratings, the result. */
function caseFor({ bench_player_in: name, case: argument, ratings, summary }) {
  const unsaid = argument && sentences(ratings).filter((s) => !argument.includes(s)).join(" ");
  return [`**The case for ${name}.** ${argument || ratings}`, unsaid, summary].filter(Boolean).join("\n\n");
}

/** The text an agent replied with. The runtime hands it over as JSON. */
function wordsOf(content) {
  try {
    return String(JSON.parse(content).text || "").trim();
  } catch {
    return "";
  }
}
