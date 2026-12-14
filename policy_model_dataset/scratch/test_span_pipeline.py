import json
import re
import math
import difflib
import time
from collections import Counter
from typing import Dict, List, Tuple, Optional, Set

def compute_wer(ref: str, hyp: str) -> float:
    ref_words = re.findall(r"\b\w+\b", ref.lower())
    hyp_words = re.findall(r"\b\w+\b", hyp.lower())
    n = len(ref_words)
    m = len(hyp_words)
    if n == 0: return 0.0 if m == 0 else 1.0
    if m == 0: return 1.0
    prev = list(range(m + 1))
    curr = [0] * (m + 1)
    for i in range(1, n + 1):
        curr[0] = i
        r_w = ref_words[i - 1]
        for j in range(1, m + 1):
            cost = 0 if r_w == hyp_words[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev, curr = curr, prev
    return prev[m] / n

def char_similarity(ref: str, hyp: str) -> float:
    return difflib.SequenceMatcher(None, ref.lower(), hyp.lower(), autojunk=False).ratio()

# Load words from sft_train.json refined_text
with open("data/sft_train.json") as f:
    train = json.load(f)

vocab = set()
for item in train:
    vocab.update(re.findall(r"\b[a-zA-Z]+\b", item["refined_text"].lower()))

extra_words = {
    "thyme", "loch", "lochs", "cue", "cues", "colonel", "colonels", "faze", "fazes",
    "peace", "peaces", "scene", "scenes", "bin", "bins", "flock", "flocks", "leek", "leeks",
    "bare", "bear", "plane", "plain", "brake", "break", "brakes", "breaks", "hour", "our",
    "hours", "ours", "two", "too", "to", "four", "for", "fours", "inn", "in", "inns", "buy",
    "by", "buys", "weight", "wait", "weights", "waits", "write", "right", "writes", "rights",
    "sight", "site", "sights", "sites", "forty", "twelve", "eight", "sixteen", "thirty",
    "twenty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand",
    "million", "zero", "one", "three", "five", "six", "seven", "nine", "ten", "eleven",
    "thirteen", "fourteen", "fifteen", "seventeen", "eighteen", "nineteen", "first",
    "second", "third", "fifth", "seventh", "eighth", "ninth", "tenth", "twelfth",
    "dot", "dash", "equals", "minus", "plus", "slash", "star", "hash", "percent",
    "true", "false", "null", "none", "void", "gnats", "lama", "laura", "she", "he", "it",
    "we", "they", "i", "you", "me", "him", "her", "us", "them", "my", "your", "his", "their",
    "our", "mine", "yours", "hers", "theirs", "ours", "this", "that", "these", "those",
    "where", "wear", "wears", "witch", "witches", "wile", "wiles", "steak", "steaks",
    "cis", "val", "hi", "rheum", "grate", "grates", "led", "red", "holed", "whirled",
    "cheque", "cheques", "bass", "rode", "rodes", "steal", "steals", "fare", "fares",
    "mane", "manes", "bored", "roll", "rolls", "waist", "waists", "peter", "troll", "trolls",
    "cloves", "lick", "crops", "plants", "stripes", "teems", "mod", "sauce", "sauces",
    "route", "routes", "rapper", "rappers", "tail", "tails", "principle", "principles",
    "weak", "weaks", "floor", "floors", "cord", "cords", "bell", "bells", "bark", "barks",
    "pat", "tie", "ties", "spoil", "spoils", "ear", "ears", "cable", "cables", "stir", "stirs",
    "cuts", "scent", "scents", "sales", "flame", "flames", "cup", "cups", "ship", "ships",
    "team", "teams", "partly", "oats", "oat", "five", "draft", "drafts", "pour", "pours",
    "packs", "legion", "legions", "quincy", "latter", "latters", "loch", "lochs",
    "door", "doors", "cur", "curs", "sure", "sures", "bunk", "bunks", "section", "sections",
    "hits", "tract", "tracts", "action", "actions", "back", "backs", "shun", "shuns",
    "bull", "bulls", "cents", "dense", "clerk", "clerks", "her", "hers", "wing", "wings",
    "ring", "rings", "sing", "sings", "king", "kings", "ting", "tings", "ding", "dings",
    "mammary", "insure"
}
vocab.update(extra_words)

banned_non_words = {
    "minut", "automat", "releas", "terminat", "thinkin", "configur", "approv", "replacin",
    "stallin", "rollin", "addin", "improvin", "durin", "regardin", "processin", "runnin",
    "checkin", "routin", "testin", "streamin", "trackin", "trainin", "monitorin", "blockin"
}

def is_clean_real_words(s: str) -> bool:
    tokens = re.findall(r"\b[a-zA-Z]+\b", s.lower())
    for t in tokens:
        if t in banned_non_words or t not in vocab:
            return False
    return True

# ---------------------------------------------------------------------------
# Acoustic Rules
# ---------------------------------------------------------------------------

# M1: Multi-word boundary shifts & compound phonetic splits (Always prioritized)
M1_RAW: List[Tuple[str, str]] = [
    ("asynchronous", "a sink cronus"),
    ("database", "day to base"), ("databases", "day to bases"),
    ("pipeline", "pipe lane"), ("pipelines", "pipe lanes"),
    ("bottleneck", "bought all neck"), ("bottlenecks", "bought all necks"),
    ("deadlock", "dead loch"), ("deadlocks", "dead lochs"),
    ("timeout", "thyme out"), ("timeouts", "thyme outs"),
    ("throughput", "true put"), ("throughputs", "true puts"),
    ("bandwidth", "banned with"), ("bandwidths", "banned withs"),
    ("metadata", "med a day to"),
    ("container", "can tain her"), ("containers", "can tain hers"),
    ("infrastructure", "in fry structure"), ("infrastructures", "in fry structures"),
    ("packet", "back it"), ("packets", "back its"),
    ("delivery", "the liver ee"), ("deliveries", "the liver ees"),
    ("upstream", "cup stream"), ("upstreams", "cup streams"),
    ("downstream", "drown stream"), ("downstreams", "drown streams"),
    ("limiter", "rim it door"), ("limiters", "rim it doors"),
    ("broker", "broke her"), ("brokers", "broke hers"),
    ("publisher", "public sure"), ("publishers", "public sures"),
    ("latency", "late in see"), ("unless", "and less"),
    ("circuit breaker", "circuit break her"), ("circuit breakers", "circuit break hers"),
    ("microservices", "my crow services"), ("microservice", "my crow service"),
    ("real-time", "real thyme"), ("real time", "real thyme"),
    ("pull-up", "pull cup"), ("pull-ups", "pull cups"),
    ("chip-select", "ship select"), ("chip-selects", "ship selects"),
    ("non-blocking", "none block king"), ("high-throughput", "high true put"),
    ("high-speed", "hi speed"), ("two-phase", "two faze"),
    ("key-value", "key val you"), ("read-only", "red only"),
    ("event-driven", "he vent driven"),
    ("next sprint", "neck sprint"), ("next week", "neck week"),
    ("next month", "neck month"), ("next year", "neck year"),
    ("next step", "neck step"), ("due to", "do to"),
    ("point in time", "point in thyme"), ("end to end", "end two end"),
    ("according to", "a cord ding too"),
    ("in the", "into"), ("to the", "too the"), ("for a", "four a"),
    ("by the", "buy the"), ("dinner bill", "dinner bell"),
    ("store card", "store cord"), ("smart contract", "smart contact"),
    ("smart contracts", "smart contacts"), ("mobile robots", "mobile row bots"),
    ("lower back", "lower bark"), ("credit card", "credit cord"),
    ("credit cards", "credit cords"), ("idempotent", "item potent"),
    ("automatic", "ought to matic"), ("automatically", "ought to matic lee"),
    ("singleton", "single ton"), ("schema", "ski ma"), ("schemas", "ski mas"),
    ("load balancer", "lone balance sir"), ("load balancers", "lone balance sirs"),
    ("ingress", "in grease"), ("deconstruct", "decon struck"),
    ("unauthenticated", "on authentic gated"), ("identity", "eye dentity"),
    ("contiguous", "can dig you us"), ("fragmentation", "fragment station"),
    ("telemetry", "tell emetry"), ("intermittent", "inner mittent"),
    ("interfaces", "inner faces"), ("interface", "inner face"),
    ("Tuesday", "Choose day"), ("Wednesday", "Whens day"),
    ("Thursday", "Thirst day"), ("Friday", "Fry day"),
    ("Saturday", "Sat her day"), ("Sunday", "Sun day"),
    ("checkout", "cheque out"), ("checkouts", "cheque outs"),
    ("furthermore", "father more"), ("cross-cluster", "across cluster"),
    ("cross-region", "across region"), ("write-ahead", "right a head"),
    ("time-series", "thyme serious"), ("zero-copy", "zero poppy"),
    ("keep-alive", "keep a life"), ("high-priority", "high prior tea"),
    ("dead-letter", "dead latter"), ("failover", "fail oar ver"),
    ("failovers", "fail oar vers"), ("within", "in side"), ("without", "with ought"),
    ("because", "be cause"), ("below", "be low"),
    ("calculations", "calculate shuns"), ("calculation", "calculate shun"),
    ("overloaded", "over loaded"), ("overload", "over load"),
    ("consequently", "can sequence lee"), ("restore", "re store"),
    ("rendering", "render ring"), ("lighting", "light wing"),
    ("component", "can pony meant"), ("components", "can pony meants"),
    ("forever", "for ever"), ("outside", "out side"), ("inside", "in side"),
    ("dependency", "depend in see"), ("dependencies", "depend in sees"),
    ("re-rendering", "re render ring"), ("peripheral", "per if er all"),
    ("peripherals", "per if er alls"), ("memory-mapped", "memory mapped"),
    ("synchronization", "sink row nigh zation"),
    ("barrier", "bear ear"), ("barriers", "bear ears"),
    ("instruction", "in struct shun"), ("instructions", "in struct shuns"),
    ("registers", "red just stirs"), ("register", "red just stir"),
    ("subsequent", "sub sequence"), ("operations", "operate shuns"),
    ("operation", "operate shun"), ("environment", "environ meant"),
    ("environments", "environ meants"), ("management", "manage meant"),
    ("deployment", "deploy meant"), ("deployments", "deploy meants"),
    ("statement", "state meant"), ("statements", "state meants"),
    ("requirement", "require meant"), ("requirements", "require meants"),
    ("document", "dock you meant"), ("documents", "dock you meants"),
    ("payment", "pay meant"), ("payments", "pay meants"),
    ("agreement", "agree meant"), ("agreements", "agree meants"),
    ("assessment", "assess meant"), ("assessments", "assess meants"),
    ("movement", "move meant"), ("movements", "move meants"),
    ("scalable", "scale a bull"), ("reliable", "rely a bull"),
    ("predictable", "predict a bull"), ("flexible", "flex a bull"),
    ("across", "a cross"), ("during", "due ring"), ("instead", "in stead"),
    ("into", "in too"), ("worker", "work her"), ("workers", "work hers"),
    ("milliseconds", "milli seconds"), ("millisecond", "milli second"),
    ("percent", "per cent"), ("storage", "store ridge"),
    ("automated", "ought to mated"), ("engineers", "engine nears"),
    ("engineer", "engine near"), ("before", "bee four"),
    ("updates", "up dates"), ("update", "up date"),
    ("network", "net work"), ("networks", "net works"),
    ("gateway", "gate way"), ("gateways", "gate ways"),
    ("standup", "stand up"), ("standups", "stand ups"),
    ("ensure", "in sure"), ("ensures", "in sures"),
    ("incident", "in see dent"), ("incidents", "in see dents"),
    ("containment", "contain meant"), ("outages", "out ages"),
    ("outage", "out age"), ("enforce", "in force"), ("enforces", "in forces"),
    ("reliability", "rely ability"), ("conducted", "can duck did"),
    ("architectural", "architect your all"), ("github", "get hub"),
    ("GitHub", "get hub"), ("basecamp", "bass camp"), ("Basecamp", "bass camp"),
    ("windsurf", "wind surf"), ("Windsurf", "wind surf"),
    ("engineering", "engine near ring"), ("persistence", "per sister ends"),
    ("messaging", "message king"), ("replacing", "re place sing"),
    ("quorum", "court room"), ("counsel", "council"),
]
M1_RULES = M1_RAW

# M2: Jargon & CLI
M2_RAW: List[Tuple[str, str]] = [
    ("kubectl", "kube control"), ("kubernetes", "coober net ease"),
    ("Kubernetes", "coober net ease"), ("nginx", "engine X"),
    ("postgresql", "post gres Q L"), ("postgres", "post gres"),
    ("mongodb", "mongo D B"), ("rabbitmq", "rabbit em cue"),
    ("RabbitMQ", "rabbit em cue"), ("grpc", "G R P C"),
    ("oauth", "O auth"), ("terraform", "terra form"),
    ("Terraform", "terra form"), ("docker", "dock her"),
    ("Docker", "dock her"), ("kernel", "colonel"),
    ("kernels", "colonels"), ("node", "note"), ("nodes", "notes"),
    ("pod", "part"), ("pods", "parts"), ("queue", "cue"), ("queues", "cues"),
    ("api", "A P I"), ("dns", "dee en ess"), ("DNS", "dee en ess"),
    ("gpu", "G P U"), ("GPU", "G P U"), ("cpu", "C P U"), ("CPU", "C P U"),
    ("cli", "C L I"), ("tls", "tea el ess"), ("TLS", "tea el ess"),
    ("ssl", "ess ess el"), ("SSL", "ess ess el"),
    ("ssh", "ess ess aitch"), ("SSH", "ess ess aitch"),
    ("daemonset", "demon set"), ("daemonsets", "demon sets"),
    ("daemon", "demon"), ("daemons", "demons"),
    ("Llama", "lama"), ("LoRA", "laura"), ("FastAPI", "fast a p i"),
    ("Pydantic", "pie dantic"), ("Uvicorn", "you be corn"),
    ("syslog", "sis log"), ("journalctl", "journal control"),
    ("systemd", "system D"), ("ONNX", "on ix"),
    ("TensorRT", "ten sore R T"), ("CUDA", "could a"),
    ("EBITDA", "he bit da"), ("tmux", "tea mux"),
    ("Neovim", "knee oh vim"), ("Debian", "debbie in"),
    ("Kafka", "calf car"), ("redis", "read is"), ("Redis", "read is"),
    ("tcpdump", "tea see pee dump"), ("wireshark", "wire shark"),
    ("UDP", "you dee pee"), ("TCP", "tea see pee"),
    ("CNI", "see en eye"), ("JSON", "jay son"),
]
M2_RULES = M2_RAW

# M3: Inflection & Gerund Shifts
M3_RAW: List[Tuple[str, str]] = [
    ("streaming", "stream wing"), ("monitoring", "monitor ring"),
    ("handling", "hand ring"), ("replacing", "re place sing"),
    ("tracking", "track king"), ("parsing", "pass sing"),
    ("migrating", "my grating"), ("building", "bill ding"),
    ("testing", "test ting"), ("allocating", "all locating"),
    ("blocking", "block king"), ("training", "tray ning"),
    ("processing", "process sing"), ("running", "run ring"),
    ("checking", "check king"), ("serving", "serve wing"),
    ("routing", "route king"), ("scaling", "scale wing"),
    ("writing", "write ting"), ("calling", "call wing"),
    ("logging", "log king"), ("polling", "pole ling"),
    ("failing", "fail wing"), ("retrying", "re try wing"),
    ("locking", "lock king"), ("backing", "back king"),
    ("dropping", "drop ping"), ("setting", "set thing"),
    ("rates", "rate"), ("maps", "map"), ("dropped", "drop"),
    ("baked", "bake"), ("keeps", "keep"), ("depends", "depend"),
    ("writes", "write"), ("tests", "test"), ("accepts", "accept"),
    ("bits", "bit"), ("clocks", "clock"), ("devices", "device"),
    ("services", "service"), ("servers", "server"), ("clients", "client"),
    ("tasks", "task"), ("jobs", "job"), ("circuits", "circuit"),
    ("signals", "signal"), ("instances", "instance"), ("threads", "thread"),
    ("tables", "table"), ("queries", "query"), ("metrics", "metric"),
    ("events", "event"), ("traces", "trace"), ("records", "record"),
    ("rows", "row"), ("columns", "column"), ("shards", "shard"),
    ("partitions", "partition"), ("models", "model"), ("layers", "layer"),
    ("weights", "weight"), ("gradients", "gradient"), ("tokens", "token"),
    ("vectors", "vector"), ("arrays", "array"), ("tensors", "tensor"),
    ("variables", "variable"), ("functions", "function"), ("classes", "class"),
    ("objects", "object"), ("methods", "method"), ("modules", "module"),
    ("packages", "package"), ("libraries", "library"),
    ("applications", "application"), ("programs", "program"),
    ("until", "and till"), ("whether", "weather"),
]
M3_RULES = M3_RAW

# M4: Numbers & Spoken Code
M4_RAW: List[Tuple[str, str]] = [
    ("0", "zero"), ("1", "one"), ("2", "two"), ("3", "three"), ("4", "four"),
    ("5", "five"), ("6", "six"), ("7", "seven"), ("8", "eight"), ("9", "nine"),
    ("10", "ten"), ("12", "twelve"), ("14", "fourteen"), ("16", "sixteen"),
    ("20", "twenty"), ("24", "twenty four"), ("30", "thirty"), ("32", "thirty two"),
    ("40", "forty"), ("50", "fifty"), ("60", "sixty"), ("75", "seventy five"),
    ("90", "ninety"), ("100", "one hundred"),
    (".py", " dot pie"), (".sh", " dot ess aitch"),
    (".json", " dot jay son"), (".yaml", " dot yam el"),
    (".yml", " dot yam el"), ("==", " equals equals "),
    ("!=", " not equals "), ("<=", " less than or equal "),
    (">=", " greater than or equal "), ("->", " to "),
]
M4_RULES = M4_RAW

# M6: Homophones
M6_RAW: List[Tuple[str, str]] = [
    ("cache", "cash"), ("caches", "cashes"), ("caching", "cashing"),
    ("serial", "cereal"), ("bytes", "bites"), ("byte", "bite"),
    ("phase", "faze"), ("phases", "fazes"), ("source", "sauce"),
    ("sources", "sauces"), ("root", "route"), ("roots", "routes"),
    ("leak", "leek"), ("leaks", "leeks"), ("wrapper", "rapper"),
    ("wrappers", "rappers"), ("block", "flock"), ("blocks", "flocks"),
    ("their", "there"), ("there", "their"), ("they're", "there"),
    ("see", "sea"), ("seen", "scene"), ("been", "bin"),
    ("right", "write"), ("site", "sight"), ("sites", "sights"),
    ("brake", "break"), ("brakes", "breaks"), ("steel", "steal"),
    ("bare", "bear"), ("plane", "plain"), ("wait", "weight"),
    ("waist", "waste"), ("peace", "piece"), ("board", "bored"),
    ("role", "roll"), ("roles", "rolls"), ("principal", "principle"),
    ("weak", "week"), ("floor", "flaw"), ("cord", "card"),
    ("bell", "bill"), ("lead", "led"), ("read", "red"),
    ("new", "knew"), ("know", "no"), ("way", "weigh"),
    ("some", "sum"), ("hear", "here"), ("here", "hear"),
    ("great", "grate"), ("fair", "fare"), ("road", "rode"),
    ("roads", "rodes"), ("whole", "haul"), ("pause", "paws"),
    ("sweet", "suite"), ("meat", "meet"), ("stale", "tail"),
    ("shadow", "shallow"), ("frame", "flame"), ("we", "wee"),
    ("wrap", "rap"), ("Wrap", "Rap"), ("check", "cheque"),
    ("state", "steak"), ("clock", "clerk"), ("write", "right"),
    ("bit", "bite"), ("data", "day to"), ("smooth", "smoother"),
    ("effect", "affect"), ("stable", "stay bull"), ("thread", "threat"),
    ("threads", "threats"), ("team", "teem"), ("teams", "teems"),
    ("load", "lode"), ("loads", "lodes"), ("our", "hour"),
    ("for", "four"), ("to", "too"), ("by", "buy"),
    ("in", "inn"), ("and", "an"), ("of", "have"),
    ("so", "sew"), ("be", "bee"), ("or", "oar"),
    ("one", "won"), ("two", "to"),
]
M6_RULES = M6_RAW

# High-dissimilarity fallback substitutions for dropping char similarity
UNIVERSAL_FALLBACK_RAW: List[Tuple[str, str]] = [
    ("the", "a"), ("a", "the"),
    ("is", "are"), ("are", "is"),
    ("was", "were"), ("were", "was"),
    ("on", "in"), ("at", "in"),
    ("under", "below"), ("below", "under"),
    ("to", "too"), ("for", "four"),
    ("in", "inn"), ("our", "hour"),
    ("by", "buy"), ("there", "their"),
    ("see", "sea"), ("new", "knew"),
    ("right", "write"), ("site", "sight"),
    ("wait", "weight"), ("way", "weigh"),
    ("know", "no"), ("and", "an"),
    ("of", "have"), ("so", "sew"),
    ("into", "in two"), ("tests", "test"),
    ("test", "taste"), ("unit", "you knit"),
    ("furthermore", "father more"), ("throughout", "threw out"),
    ("using", "use sing"), ("during", "due ring"),
    ("before", "bee four"), ("through", "threw"),
    ("while", "wile"), ("where", "wear"),
    ("which", "witch"), ("all", "awl"),
    ("any", "any won"), ("some", "sum"),
    ("no", "know"), ("not", "knot"),
    ("more", "moor"), ("good", "could"),
    ("great", "grate"), ("high", "hi"),
    ("large", "lodge"), ("can", "may"),
    ("will", "would"), ("would", "will"),
    ("could", "can"), ("across", "a cross"),
    ("with", "width"), ("instead", "in stead"),
    ("daily", "day lee"), ("standup", "stand up"),
    ("inside", "in side"), ("database", "day to base"),
]
UNIVERSAL_FALLBACK = UNIVERSAL_FALLBACK_RAW

def clean_markdown_and_dictate(text: str) -> str:
    text = re.sub(r'```[a-zA-Z]*\n?', ' ', text)
    text = text.replace('```', ' ')
    text = re.sub(r'^\s*#+\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'#+\s*', '', text)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n\s*[-*+]\s+', '. ', text)
    text = re.sub(r'^\s*\d+\.\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n\s*\d+\.\s+', '. ', text)
    text = text.replace('**', '').replace('*', '').replace('`', '').replace('~~', '')
    text = re.sub(r'\[([^\]]+)\]\([^\)]+\)', r'\1', text)
    text = re.sub(r'!\[([^\]]*)\]\([^\)]+\)', r'\1', text)
    text = re.sub(r'^\s*>\s*', '', text, flags=re.MULTILINE)
    text = text.replace('|', ' ')
    text = re.sub(r'<[^>]+>', ' ', text)
    text = text.replace('->', ' to ')
    text = text.replace('==', ' equals equals ')
    text = text.replace('!=', ' not equals ')
    text = text.replace('<=', ' less than or equal ')
    text = text.replace('>=', ' greater than or equal ')
    text = text.replace('.py', ' dot pie')
    text = text.replace('.sh', ' dot ess aitch')
    text = text.replace('.json', ' dot jay son')
    text = text.replace('.yaml', ' dot yam el')
    text = text.replace('.yml', ' dot yam el')
    text = re.sub(r'\n\s*\n', '. ', text)
    text = re.sub(r'\n+', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()

def transform_sample_span(
    refined_text: str,
    batch_idx: int,
    batch_rule_counts: Counter,
    batch_mech_counts: Counter
) -> str:
    cleaned = clean_markdown_and_dictate(refined_text)
    rotated_mech_id = 2 + (batch_idx % 4)  # 2, 3, 4, 5

    # Build active candidate pool
    # Pri 0: M1 (Multi-Word Boundary Shifts)
    # Pri 1: Rotated mechanism
    # Pri 2: M6 (Homophones)
    # Pri 3: Universal fallback
    primary_pool: List[Tuple[str, str, int, int]] = []
    for s, d in M1_RULES:
        primary_pool.append((s, d, 1, 0))

    if rotated_mech_id == 2:
        for s, d in M2_RULES:
            primary_pool.append((s, d, 2, 1))
    elif rotated_mech_id == 3:
        for s, d in M3_RULES:
            primary_pool.append((s, d, 3, 1))
    elif rotated_mech_id == 4:
        for s, d in M4_RULES:
            primary_pool.append((s, d, 4, 1))

    for s, d in M6_RULES:
        primary_pool.append((s, d, 6, 2))

    fallback_pool: List[Tuple[str, str, int, int]] = []
    for s, d in UNIVERSAL_FALLBACK:
        fallback_pool.append((s, d, 6, 3))

    # Split into sentences
    segments = re.split(r'((?<=[a-zA-Z0-9])[\.\?!;]\s+)', cleaned)
    transformed_segments = []
    sample_rule_usage: Set[Tuple[str, str]] = set()

    for i in range(0, len(segments), 2):
        sent = segments[i]
        delim = segments[i+1] if i+1 < len(segments) else ""
        if not sent.strip():
            transformed_segments.append(sent + delim)
            continue

        words = re.findall(r'\b\w+\b', sent)
        n_words = len(words)
        if n_words == 0:
            transformed_segments.append(sent + delim)
            continue

        # Calibrated targets: ~32% modified words per sentence
        if n_words >= 8:
            min_mod_target = max(2, int(math.ceil(0.20 * n_words)))
            target_mod = max(min_mod_target, int(round(0.32 * n_words)))
        elif n_words >= 6:
            min_mod_target = 1
            target_mod = 2
        else:
            min_mod_target = 1 if n_words >= 3 else 0
            target_mod = 1

        # Find all matchable spans in this sentence
        # A candidate is (start, end, src, dst, mech, pri, word_count)
        candidates = []
        for src, dst, mech, pri in primary_pool:
            if batch_rule_counts[(src, dst)] >= 7 or (src, dst) in sample_rule_usage:
                continue
            pat = r'\b' + re.escape(src) + r'\b'
            for m in re.finditer(pat, sent, flags=re.IGNORECASE):
                w_cnt = len(re.findall(r'\b\w+\b', src))
                candidates.append((m.start(), m.end(), src, dst, mech, pri, w_cnt))

        # Sort candidates: prioritize lower pri (M1=0, rot=1, M6=2), then longer phrases
        candidates.sort(key=lambda x: (x[5], -x[6], x[0]))

        # Select non-overlapping spans
        chosen_spans = [] # list of (start, end, dst, src, mech, w_cnt)
        occupied = [False] * len(sent)
        mod_words_count = 0

        for start, end, src, dst, mech, pri, w_cnt in candidates:
            if mod_words_count >= target_mod:
                break
            if batch_rule_counts[(src, dst)] >= 7 or (src, dst) in sample_rule_usage:
                continue
            if any(occupied[start:end]):
                continue
            # Mark occupied
            for idx in range(start, end):
                occupied[idx] = True
            chosen_spans.append((start, end, dst, src, mech, w_cnt))
            mod_words_count += w_cnt
            sample_rule_usage.add((src, dst))
            batch_rule_counts[(src, dst)] += 1
            batch_mech_counts[mech] += 1

        # If mod_words_count < min_mod_target, try fallback pool
        if mod_words_count < min_mod_target:
            fb_candidates = []
            for src, dst, mech, pri in fallback_pool:
                if batch_rule_counts[(src, dst)] >= 7 or (src, dst) in sample_rule_usage:
                    continue
                pat = r'\b' + re.escape(src) + r'\b'
                for m in re.finditer(pat, sent, flags=re.IGNORECASE):
                    if not any(occupied[m.start():m.end()]):
                        w_cnt = len(re.findall(r'\b\w+\b', src))
                        fb_candidates.append((m.start(), m.end(), src, dst, mech, pri, w_cnt))

            fb_candidates.sort(key=lambda x: (x[5], -x[6], x[0]))
            for start, end, src, dst, mech, pri, w_cnt in fb_candidates:
                if mod_words_count >= min_mod_target:
                    break
                if batch_rule_counts[(src, dst)] >= 7 or (src, dst) in sample_rule_usage:
                    continue
                if any(occupied[start:end]):
                    continue
                for idx in range(start, end):
                    occupied[idx] = True
                chosen_spans.append((start, end, dst, src, mech, w_cnt))
                mod_words_count += w_cnt
                sample_rule_usage.add((src, dst))
                batch_rule_counts[(src, dst)] += 1
                batch_mech_counts[mech] += 1

        # Hard Guarantee: if n_words >= 6 and mod_words_count == 0, force swap common function word
        if n_words >= 6 and mod_words_count == 0:
            for w in words:
                w_l = w.lower()
                swap = None
                if w_l in ("the", "a", "an"):
                    swap = "a" if w_l != "a" else "the"
                elif w_l in ("is", "are"):
                    swap = "are" if w_l == "is" else "is"
                elif w_l in ("to", "too"):
                    swap = "too" if w_l == "to" else "to"
                elif w_l in ("for", "four"):
                    swap = "four" if w_l == "for" else "for"
                elif w_l in ("in", "inn"):
                    swap = "inn" if w_l == "in" else "in"
                elif w_l in ("our", "hour"):
                    swap = "hour" if w_l == "our" else "our"
                elif w_l in ("by", "buy"):
                    swap = "buy" if w_l == "by" else "by"
                elif w_l in ("and", "an"):
                    swap = "an" if w_l == "and" else "and"
                elif w_l in ("on", "at"):
                    swap = "in"
                elif w_l == "under":
                    swap = "below"

                if swap:
                    pat = r'\b' + re.escape(w) + r'\b'
                    m = re.search(pat, sent, flags=re.IGNORECASE)
                    if m and not any(occupied[m.start():m.end()]):
                        for idx in range(m.start(), m.end()):
                            occupied[idx] = True
                        chosen_spans.append((m.start(), m.end(), swap, w, 6, 1))
                        mod_words_count += 1
                        batch_mech_counts[6] += 1
                        break

        # Reconstruct sentence from non-overlapping chosen spans
        # Sort chosen_spans by start ascending
        chosen_spans.sort(key=lambda x: x[0])
        pieces = []
        last_idx = 0
        for start, end, dst, src, mech, w_cnt in chosen_spans:
            pieces.append(sent[last_idx:start])
            # Preserve capitalization of original if capitalized
            orig = sent[start:end]
            if orig.istitle() and len(dst) > 0:
                pieces.append(dst[0].upper() + dst[1:])
            elif orig.isupper() and len(dst) > 0:
                pieces.append(dst.upper())
            else:
                pieces.append(dst)
            last_idx = end
        pieces.append(sent[last_idx:])
        t_sent = "".join(pieces)
        transformed_segments.append(t_sent + delim)

    result = "".join(transformed_segments)
    result = re.sub(r'\s+', ' ', result).strip()

    # Whole-sample WER and Similarity check
    cur_wer = compute_wer(refined_text, result)
    cur_sim = char_similarity(refined_text, result)

    # If similarity is still > 0.920, do fine-tuning passes
    if (cur_sim > 0.920 or cur_wer < 0.250) and cur_wer < 0.380:
        for src, dst in UNIVERSAL_FALLBACK:
            if batch_rule_counts[(src, dst)] >= 7 or (src, dst) in sample_rule_usage:
                continue
            pat = r'\b' + re.escape(src) + r'\b'
            if re.search(pat, result, flags=re.IGNORECASE):
                cand = re.sub(pat, dst, result, count=1, flags=re.IGNORECASE)
                cand_wer = compute_wer(refined_text, cand)
                if cand_wer <= 0.400:
                    result = cand
                    sample_rule_usage.add((src, dst))
                    batch_rule_counts[(src, dst)] += 1
                    batch_mech_counts[6] += 1
                    cur_wer = cand_wer
                    cur_sim = char_similarity(refined_text, result)
                    if cur_sim <= 0.920 and 0.250 <= cur_wer <= 0.400:
                        break

    return result

if __name__ == "__main__":
    with open("data/left_samples.json") as f:
        test_samples = json.load(f)[:100]

    print("\nTesting transform_sample_span on 100 samples across 10 batches...")
    t0 = time.time()
    all_wers = []
    all_sims = []
    pristine_violations = 0
    multi_sent_violations = 0
    batch_m1_ratios = []
    batch_max_rule_pcts = []

    for b in range(10):
        b_batch = test_samples[b*10 : (b+1)*10]
        b_rule_counts = Counter()
        b_mech_counts = Counter()

        for idx, item in enumerate(b_batch):
            ref = item["refined_text"]
            raw = transform_sample_span(ref, b, b_rule_counts, b_mech_counts)

            wer = compute_wer(ref, raw)
            sim = char_similarity(ref, raw)
            all_wers.append(wer)
            all_sims.append(sim)

            # Check sentences
            ref_sents = [s.strip() for s in re.split(r'[.!?]+', clean_markdown_and_dictate(ref)) if s.strip()]
            for s in ref_sents:
                w_s = re.findall(r'\b\w+\b', s)
                if len(w_s) >= 6 and s.lower() in raw.lower():
                    pristine_violations += 1
                if len(w_s) >= 8 and s.lower() in raw.lower():
                    multi_sent_violations += 1

        total_edits = sum(b_mech_counts.values())
        m1_edits = b_mech_counts[1]
        m1_ratio = (m1_edits / max(1, total_edits)) * 100
        batch_m1_ratios.append(m1_ratio)

        max_rule_count = max(b_rule_counts.values()) if b_rule_counts else 0
        max_rule_pct = (max_rule_count / max(1, total_edits)) * 100
        batch_max_rule_pcts.append(max_rule_pct)

    t1 = time.time()
    print(f"Completed 100 samples in {t1-t0:.2f}s ({(t1-t0)/100*1000:.1f}ms/sample)")
    print(f"WER stats: min={min(all_wers)*100:.1f}%, max={max(all_wers)*100:.1f}%, mean={sum(all_wers)/len(all_wers)*100:.1f}%")
    print(f"Sim stats: min={min(all_sims)*100:.1f}%, max={max(all_sims)*100:.1f}%, mean={sum(all_sims)/len(all_sims)*100:.1f}%")
    print(f"Samples with WER in [25.0%, 40.0%]: {sum(1 for w in all_wers if 0.25 <= w <= 0.40)} / 100")
    print(f"Samples with WER in [20.0%, 45.0%]: {sum(1 for w in all_wers if 0.20 <= w <= 0.45)} / 100")
    print(f"Samples with Sim <= 92.0%: {sum(1 for s in all_sims if s <= 0.920)} / 100")
    print(f"Pristine sentence violations (>= 6 words): {pristine_violations}")
    print(f"Multi-sentence violations (>= 8 words): {multi_sent_violations}")
    print(f"Batch M1 (boundary shift) ratio min={min(batch_m1_ratios):.1f}%, max={max(batch_m1_ratios):.1f}%, mean={sum(batch_m1_ratios)/len(batch_m1_ratios):.1f}% (target >= 15%)")
    print(f"Batch max single-rule pct min={min(batch_max_rule_pcts):.1f}%, max={max(batch_max_rule_pcts):.1f}%, mean={sum(batch_max_rule_pcts)/len(batch_max_rule_pcts):.1f}% (target <= 12%)")
