"""Hand-authored scenes: an offline gallery that shows off the 3D layer with no API key,
and few-shot examples of what a great scene looks like."""

from __future__ import annotations

import re

from pyxi.scenes.spec import SceneEdge, SceneNode, SceneSpec, SceneStep


def _e(a: str, b: str, label: str | None = None, kind: str = "flow", **kw) -> SceneEdge:
    return SceneEdge(source=a, target=b, label=label, kind=kind, **kw)


def https() -> SceneSpec:
    """One message, sent twice: first so anyone on the way can read it, then so nobody can."""
    return SceneSpec(
        title="How HTTPS keeps you safe",
        subtitle="The same password, sent twice",
        layout="free",
        theme="aurora",
        nodes=[
            SceneNode(
                id="you", label="Your browser", shape="laptop", position=[-4.4, 0, 0], size=1.25
            ),
            SceneNode(
                id="site",
                label="example.com",
                shape="server",
                position=[4.4, 0, 0],
                color="#c6b8ff",
                size=1.2,
            ),
            SceneNode(
                id="snoop",
                label="Someone on the same Wi-Fi",
                shape="eye",
                position=[0, -2.0, 0.4],
                color="#ff8f9f",
                size=0.95,
            ),
            SceneNode(
                id="ca",
                label="Certificate authority",
                shape="shield",
                detail="your browser trusts it",
                position=[1.7, 2.9, -0.4],
                color="#8fe3d0",
                size=0.9,
            ),
            SceneNode(
                id="key_you",
                label="Secret key",
                shape="key",
                position=[-4.4, 2.7, 0],
                color="#ffd38a",
                size=0.85,
            ),
            SceneNode(
                id="key_site",
                label="Same secret key",
                shape="key",
                position=[4.4, 2.7, 0],
                color="#ffd38a",
                size=0.85,
            ),
        ],
        edges=[
            _e("you", "site", says="password: tulip42"),
            _e("site", "you", carries="document", says="I'm example.com"),
            _e("ca", "site", "signed it", kind="dashed"),
            _e("site", "key_site", kind="link"),
            _e("you", "key_you", kind="link"),
            _e(
                "you",
                "site",
                carries="lock",
                says="password: tulip42",
                sealed=True,
                color="#ffd38a",
            ),
        ],
        steps=[
            SceneStep(
                title="An open postcard",
                narration="Without HTTPS, what you type crosses the internet like a postcard. Anyone on the way can read it.",
                focus=["you", "site", "snoop"],
                edges=["you->site#1"],
                camera="overview",
            ),
            SceneStep(
                title="Prove who you are",
                narration="So first, the site shows a certificate, signed by an authority your browser already trusts.",
                focus=["you", "site", "ca"],
                reveal=["ca"],
                edges=["ca->site", "site->you"],
                camera="overview",
            ),
            SceneStep(
                title="One key, two copies",
                narration="Then both sides work out the same secret key. The key itself is never sent, so there is nothing to steal.",
                focus=["you", "site", "key_you", "key_site"],
                reveal=["key_you", "key_site"],
                edges=["you->key_you", "site->key_site"],
                camera="overview",
            ),
            SceneStep(
                title="Nothing left to read",
                narration="Now send that password again. It is locked before it leaves, and whoever is watching sees only noise.",
                focus=["you", "site", "snoop", "key_you", "key_site"],
                edges=["you->site#2"],
                camera="overview",
            ),
        ],
    )


def pyxi_itself() -> SceneSpec:
    return SceneSpec(
        title="How Pyxi works",
        subtitle="Ears, eyes, brain, hands and a voice",
        layout="orbit",
        theme="candy",
        nodes=[
            SceneNode(
                id="brain",
                label="Brain",
                shape="sphere",
                size=1.6,
                glow=True,
                detail="works out what you mean",
            ),
            SceneNode(id="ears", label="Ears", shape="capsule", detail="hears what you ask"),
            SceneNode(id="eyes", label="Eyes", shape="eye", detail="sees your screen"),
            SceneNode(id="voice", label="Voice", shape="capsule", detail="answers out loud"),
            SceneNode(
                id="hands", label="Teammates", shape="laptop", detail="get the job done"
            ),
            SceneNode(
                id="memory", label="Memory", shape="database", detail="what was where"
            ),
            SceneNode(
                id="overlay", label="Drawing", shape="bulb", detail="points and explains"
            ),
        ],
        edges=[
            _e("ears", "brain", "what you said"),
            _e("eyes", "brain", "what you see"),
            _e("memory", "brain", "what was there", kind="dashed"),
            _e("brain", "voice", "what to say"),
            _e("brain", "overlay", "what to show"),
            _e("brain", "hands", "jobs", kind="arrow"),
            _e("hands", "brain", "results"),
        ],
        steps=[
            SceneStep(
                title="Listening",
                narration="When you hold the keys and speak, my ears turn your voice into words.",
                focus=["ears", "brain"],
                edges=["ears->brain"],
            ),
            SceneStep(
                title="Looking",
                narration="At the same moment I take a look at your screen, and at what every button on it is called.",
                focus=["eyes", "brain"],
                edges=["eyes->brain"],
            ),
            SceneStep(
                title="Remembering",
                narration="I also remember where things were, so I can find that button you saw ten minutes ago.",
                focus=["memory"],
                edges=["memory->brain"],
            ),
            SceneStep(
                title="Showing",
                narration="Then I answer with my voice, and point, circle or build a scene like this one.",
                focus=["voice", "overlay"],
                edges=["brain->voice", "brain->overlay"],
            ),
            SceneStep(
                title="Doing",
                narration="And for real work, I send a teammate like Scout to drive a browser, while you keep watching.",
                focus=["hands"],
                edges=["brain->hands", "hands->brain"],
                camera="overview",
            ),
        ],
    )


def neural_net() -> SceneSpec:
    layers = {
        "in": ["x1", "x2", "x3"],
        "h1": ["a1", "a2", "a3", "a4"],
        "h2": ["b1", "b2", "b3"],
        "out": ["y"],
    }
    nodes = []
    for depth, (layer, ids) in enumerate(layers.items()):
        for nid in ids:
            nodes.append(
                SceneNode(id=nid, label=nid, shape="sphere", size=0.6, group=layer, depth=depth)
            )
    edges = [
        _e(a, b, kind="link")
        for la, lb in (("in", "h1"), ("h1", "h2"), ("h2", "out"))
        for a in layers[la]
        for b in layers[lb]
    ]
    return SceneSpec(
        title="How a neural network learns",
        subtitle="Forward pass, error, and a nudge backwards",
        layout="grid",
        theme="blueprint",
        nodes=nodes,
        edges=edges,
        steps=[
            SceneStep(
                title="Inputs",
                narration="Numbers come in on the left: pixels, words, whatever we're learning from.",
                focus=layers["in"],
            ),
            SceneStep(
                title="Forward pass",
                narration="Each layer mixes what it receives with its weights and passes the result on.",
                focus=layers["h1"] + layers["h2"],
                edges=[f"{a}->{b}" for a in layers["in"] for b in layers["h1"]],
            ),
            SceneStep(
                title="A guess",
                narration="At the end, the network makes a guess and we measure how wrong it was.",
                focus=["y"],
            ),
            SceneStep(
                title="Learning",
                narration="Then the error flows backwards, nudging every weight a little so the next guess is better.",
                focus=[n.id for n in nodes],
                camera="overview",
            ),
        ],
    )


def git_branches() -> SceneSpec:
    return SceneSpec(
        title="Git branches, merged",
        subtitle="Why your feature branch doesn't break main",
        layout="timeline",
        theme="aurora",
        nodes=[
            SceneNode(id="c1", label="init", shape="sphere", size=0.7, group="main"),
            SceneNode(id="c2", label="add login", shape="sphere", size=0.7, group="main"),
            SceneNode(
                id="f1",
                label="try dark mode",
                shape="sphere",
                size=0.7,
                group="feature",
                color="#ec4899",
            ),
            SceneNode(
                id="f2",
                label="polish colours",
                shape="sphere",
                size=0.7,
                group="feature",
                color="#ec4899",
            ),
            SceneNode(id="c3", label="fix typo", shape="sphere", size=0.7, group="main"),
            SceneNode(id="m", label="merge", shape="sphere", size=0.9, group="main", glow=True),
        ],
        edges=[
            _e("c1", "c2", kind="link"),
            _e("c2", "c3", kind="link"),
            _e("c3", "m", kind="link"),
            _e("c2", "f1", "branch", kind="arrow"),
            _e("f1", "f2", kind="link"),
            _e("f2", "m", "merge", kind="flow"),
        ],
        steps=[
            SceneStep(
                title="Main moves on",
                narration="Main is a line of snapshots. Each commit points back to the one before.",
                focus=["c1", "c2", "c3"],
            ),
            SceneStep(
                title="A safe sandbox",
                narration="A branch starts from one commit, so you can experiment without touching main.",
                focus=["f1", "f2"],
                edges=["c2->f1"],
            ),
            SceneStep(
                title="Coming back together",
                narration="Merging weaves both histories into one new commit with two parents.",
                focus=["m"],
                edges=["f2->m"],
                camera="overview",
            ),
        ],
    )


GALLERY = {"https": https, "pyxi": pyxi_itself, "neural_net": neural_net, "git": git_branches}
TITLES = {name: fn().title for name, fn in GALLERY.items()}


# What each ready-made scene answers, when that is the whole question ("How does HTTPS work?").
_LEAD = (
    r"^\W*(?:(?:hey|hi|ok|okay|so)\W+)?(?:pyxi\W+)?(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
    r"(?:(?:explain|show me|tell me|teach me|walk me through|help me understand|i want to know)\s+)?(?:to me\s+)?"
)
_TAIL = r"(?:\s+(?:to me|for me|please|in (?:simple|plain|easy) (?:terms|words|english)|in 3d|with a picture|quickly))*[\s.!?]*$"
_WORKS = r"\s+(?:(?:actually|really)\s+)?works?"
_ASKED = {
    "https": (
        r"(?:how (?:does|do)\s+)?(?:how\s+)?https(?: encryption)?(?:" + _WORKS + r"| keeps? (?:you|me|us|my \w+) safe)",
        r"(?:what is|what's|what does)\s+https(?: (?:do|for|mean))?",
    ),
    "pyxi": (r"(?:how do\s+|how\s+)(?:you|pyxi)" + _WORKS, r"how does\s+pyxi" + _WORKS),
    "neural_net": (
        r"(?:how (?:does|do)\s+|how\s+)(?:a |an |the )?neural net(?:work)?s?(?:" + _WORKS + r"|\s+learns?)",
        r"(?:what is|what's|what are)\s+(?:a )?neural net(?:work)?s?",
    ),
    "git": (
        r"(?:how (?:does|do)\s+|how\s+)(?:git branch(?:es|ing)?|branch(?:es|ing) in git|git merg(?:es|ing)|merging in git)" + _WORKS,
        r"what (?:is|are)\s+(?:a )?git branch(?:es|ing)?",
    ),
}
_QUESTIONS = {
    name: [re.compile(_LEAD + ask + _TAIL, re.I) for ask in asks] for name, asks in _ASKED.items()
}


def asked_for(text: str) -> str | None:
    """The ready-made scene that answers this, when it is all they asked. Live, 24 December: the
    question on Pyxi's own list, "How does HTTPS work?", got two boxes and an arrow drawn on
    the spot, with the scene made for it sitting in the gallery."""
    return next((n for n, asks in _QUESTIONS.items() if any(a.match(text or "") for a in asks)), None)


def get_scene(name: str) -> SceneSpec:
    if name not in GALLERY:
        raise KeyError(f"No gallery scene {name!r}. Options: {', '.join(GALLERY)}")
    return GALLERY[name]()
