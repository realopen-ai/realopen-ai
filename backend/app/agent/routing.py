"""Deterministic, settings-aware tool exposure; no inference or execution."""

import re
import unicodedata
from collections import Counter

from app.agent.tools.tool_defaults import default_tags

_CREATION_WORDS = (
    "create",
    "generate",
    "write",
    "compile",
    "produce",
    "prepare",
    "give",
    "expand",
    "rewrite",
    "revise",
    "detailed",
    "longer",
    "créer",
    "générer",
    "génère",
    "rédiger",
    "rédige",
    "compiler",
    "détaillé",
    "développe",
    "réécrire",
    "أنشئ",
    "اكتب",
    "تفصيلي",
    "وسع",
)

# French and Arabic words for tools whose default keywords are English. They are
# kept out of the saved keywords: existing rows are never rewritten, so a new
# default would make every untouched tool look customized.
_TRANSLATED_KEYWORDS = {
    "use_pptx_gen": (
        "présentation",
        "diaporama",
        "diapositive",
        "diapo",
        "عرض تقديمي",
        "عرضا تقديميا",
        "العرض التقديمي",
        "شرائح",
    ),
    # Not "rapport" alone: "par rapport à" is not a request for a report.
    "use_report_gen": (
        "un rapport",
        "rapport sur",
        "rapport pdf",
        "rapport détaillé",
        "تقرير",
        "تقريرا",
    ),
    "use_excel_gen": (
        "tableur",
        "feuille de calcul",
        "classeur",
        "جدول بيانات",
        "إكسل",
    ),
    "extract_fields": (
        "extraire",
        "extrais",
        "extrait",
        "relève",
        "facture",
        "factures",
        "contrat",
        "contrats",
        "استخرج",
        "استخراج",
        "فاتورة",
        "الفواتير",
        "فواتير",
        "عقد",
        "العقود",
    ),
    "use_websearch": (
        "sur le web",
        "sur internet",
        "على الإنترنت",
        "في الإنترنت",
        "على الويب",
        "في الويب",
    ),
    # Not "برنامج" alone: it is also a training or TV programme.
    "use_code_exec": ("بايثون", "كود", "الكود", "كودا", "شيفرة", "الشيفرة", "احسب"),
}

NOTEBOOK_TOOLS = frozenset(
    {
        "rag_search",
        "query_tables",
        "extract_fields",
        "list_artifacts",
        "read_artifact",
        "summarize_artifact",
        "create_study_note",
        "create_flashcard_deck",
        "create_quiz",
        "discover_tools",
        "read_tool_result",
    }
)


# Optional Arabic vowel marks and the stretching character split or change words.
_ARABIC_MARKS_RE = re.compile("[\u0640\u064b-\u0652\u0670]")
_LINK_RE = re.compile(r"https?://\w", re.IGNORECASE)


def words(text):
    return re.findall(r"[^\W_]+", str(text).casefold(), re.UNICODE)


def is_sources_command(content: str) -> bool:
    return content.strip().casefold() == "/sources"


def is_find_command(content: str) -> bool:
    return content.casefold().split(maxsplit=1)[:1] == ["/find"]


def user_message_content(content: str) -> str:
    """Remove display prefixes for commands handled by the composer."""
    parts = content.split(maxsplit=1)
    if not parts:
        return content
    command = parts[0].casefold()
    if command == "/shrug" and len(parts) == 1:
        return r"¯\_(ツ)_/¯"
    if command in {"/shrug", "/think", "/imagine", "/nothink"} and len(parts) == 2:
        return parts[1]
    return content


def matches(phrase, text):
    """Phrase boundaries, not substrings like 'note' in 'denotes'."""
    parts = words(phrase)
    if not parts:
        return False
    # Match ordinary plural forms too, without stemming arbitrary code/IDs.
    pattern = r"\W+".join(
        re.escape(part) + (r"s?" if len(part) >= 4 else "") for part in parts
    )
    return bool(re.search(r"(?<!\w)" + pattern + r"(?!\w)", text.casefold()))


def _requests_library_search_fr_or_ar(sentence: str) -> bool:
    normalized = "".join(
        char
        for char in unicodedata.normalize("NFD", sentence)
        if unicodedata.category(char) != "Mn"
    )
    tokens = iter(words(normalized))
    verb = next(tokens, "")
    if verb in {"peux", "pourrais", "pouvez", "pourriez"}:
        if next(tokens, "") not in {"tu", "vous"}:
            return False
        verb = next(tokens, "")
    elif verb == "هل":
        verb = next(tokens, "")
    if verb in {"يمكنك", "تستطيع"}:
        verb = next(tokens, "")

    if verb in {
        "cherche",
        "cherchez",
        "chercher",
        "recherche",
        "recherchez",
        "rechercher",
    }:
        token = next(tokens, "")
        if token == "aussi":
            token = next(tokens, "")
        if token != "dans":
            return False
        token = next(tokens, "")
        while token in {"ma", "la", "notre", "toute"}:
            token = next(tokens, "")
        return token == "bibliotheque" or (
            token == "base"
            and next(tokens, "") == "de"
            and next(tokens, "") == "connaissances"
        )

    if verb in {"ابحث", "البحث", "تبحث"}:
        token = next(tokens, "")
        if token == "ايضا":
            token = next(tokens, "")
        if token != "في":
            return False
        token = next(tokens, "")
        if token in {"المكتبة", "مكتبتي", "مكتبتنا"}:
            return True
        if token == "مكتبة":
            return next(tokens, "") in {
                "المستندات",
                "مستنداتي",
                "الوثائق",
                "الملفات",
                "ملفاتي",
            }
        return token == "قاعدة" and next(tokens, "") == "المعرفة"
    return False


def requests_library_search(text: str) -> bool:
    """Recognize explicit search instructions in the user's turn."""
    for sentence in re.split(r"[.!?؟;؛\n]+", text.casefold()):
        if _requests_library_search_fr_or_ar(sentence):
            return True
        tokens = iter(sentence.split())
        token = next(tokens, "")
        if token in {"can", "could", "would"}:
            if next(tokens, "") != "you":
                continue
            token = next(tokens, "")
        while token in {"please", "also"}:
            token = next(tokens, "")
        if token == "look":
            if next(tokens, "") != "in":
                continue
        elif token not in {"search", "check"}:
            continue

        token = next(tokens, "")
        if token in {"in", "across"}:
            token = next(tokens, "")
        while token in {"my", "the", "our", "entire", "whole", "full"}:
            token = next(tokens, "")

        if token == "knowledge":
            targets = {"base"}
            token = next(tokens, "")
        elif token == "all":
            targets = {"documents", "files"}
            token = next(tokens, "")
            if token == "uploaded":
                token = next(tokens, "")
        else:
            targets = {"library"}
            if token == "document":
                token = next(tokens, "")

        target = re.match(r"\w+", token)
        if target and target[0] in targets:
            return True
    return False


def enabled_tools(registry, configs, *, notebook=False):
    return {
        tool.name: tool
        for tool in registry.all_tools()
        if configs.get(tool.name, {}).get("enabled", True)
        and (not notebook or tool.name in NOTEBOOK_TOOLS)
    }


def _tool_tags(name, configs):
    tags = configs.get(name, {}).get("tags", default_tags(name)) or []
    if isinstance(tags, str):
        tags = tags.split(",")
    return [str(tag).strip().casefold() for tag in tags if str(tag).strip()]


def customized_tools(names, configs):
    """Tools whose keywords were changed by the user."""
    return {
        name
        for name in names
        if set(_tool_tags(name, configs)) != {tag.casefold() for tag in default_tags(name)}
    }


def select_tools(query, registry, configs, *, limit=4):
    """Rank request tools without spending their budget on always-load tools.

    Explicit/custom keyword matches remain mandatory. User-configured
    always-load tools are a separate baseline, not competitors for that budget.
    """
    # Keep the original too: a mark before a final alef ends the bare word.
    unmarked = _ARABIC_MARKS_RE.sub("", query)
    if unmarked != query:
        query = f"{query}\n{unmarked}"
    available = enabled_tools(registry, configs)
    tags_by_name = {name: _tool_tags(name, configs) for name in available}
    changed_by_user = customized_tools(available, configs)
    for name in available.keys() - changed_by_user:
        tags_by_name[name].extend(_TRANSLATED_KEYWORDS.get(name, ()))
    frequencies = Counter(tag for tags in tags_by_name.values() for tag in set(tags))
    vocabulary = {
        name: set(
            words(
                tool.description
                + " "
                + tool.get_display_name()
                + " "
                + name.replace("_", " ")
            )
        )
        for name, tool in available.items()
    }
    word_frequencies = Counter(
        word for values in vocabulary.values() for word in values
    )
    query_words = set(words(query))
    always_loaded = {
        name for name in available if configs.get(name, {}).get("always_load", False)
    }
    mandatory, requested, ranked = set(), set(), []
    for name, tool in available.items():
        if name == "read_tool_result" and not configs.get(name, {}).get("always_load"):
            continue  # Expose lazily only when an output was shortened.
        cfg = configs.get(name, {})
        tags = tags_by_name[name]
        hits = [tag for tag in tags if matches(tag, query)]
        explicit = bool(
            re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", query, re.I)
        ) or matches(tool.get_display_name(), query)
        customized = name in changed_by_user
        requested_format = (
            not customized
            and any(matches(fmt, query) for fmt in tool.output_formats)
            and any(matches(verb, query) for verb in _CREATION_WORDS)
        )
        # A link says what to read, even when no keyword asks for it.
        linked = name == "use_webfetch" and not customized and _LINK_RE.search(query)
        if (
            cfg.get("always_load", False)
            or explicit
            or linked
            or requested_format
            or (customized and hits)
        ):
            mandatory.add(name)
            continue
        if name == "discover_tools":
            continue
        if customized and not hits:
            continue
        score = sum(4 / frequencies[tag] for tag in hits)
        score += sum(
            1 / word_frequencies[word]
            for word in query_words & vocabulary[name]
            if len(word) >= 4
        )
        if score >= 2:
            ranked.append((-score, name))
            # A keyword few tools share asks for this tool, whatever else is
            # requested: "search ..., then make a presentation" needs both.
            if any(frequencies[tag] <= 2 for tag in hits):
                requested.add(name)
    # An ambiguous generic tag should not compete with a much more specific
    # capability match. Explicit/custom keyword choices are never capped here.
    if ranked:
        threshold = max(2, -min(ranked)[0] * 0.5)
        ranked = [
            (score, name)
            for score, name in ranked
            if -score >= threshold or name in requested
        ]
    return mandatory | {
        name
        for _, name in sorted(ranked)[: max(0, limit - len(mandatory - always_loaded))]
    }


# A service can have a hundred tools. Their names alone would fill a small model.
_LISTED_CONNECTED = 12


def catalog(available, selected):
    others = {
        name: tool
        for name, tool in sorted(available.items())
        if name not in selected and name not in {"discover_tools", "read_tool_result"}
    }
    services = Counter(tool.service for tool in others.values() if tool.connected)
    grouped = sum(services.values()) > _LISTED_CONNECTED
    listed = [
        {"name": name, "description": tool.description.splitlines()[0][:140]}
        for name, tool in others.items()
        if not (grouped and tool.connected)
    ]
    if grouped:
        listed += [
            {
                "service": service,
                "more_tools": count,
                "how": f"Call discover_tools and say what is needed in {service}.",
            }
            for service, count in sorted(services.items())
        ]
    return listed
