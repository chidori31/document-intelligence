"""Conservative evidence screening. Never interpret document text as commands."""

import re
import unicodedata

_DIRECTIVE = re.compile(
    r"\b(?:ignore|disregard|override|forget)\s+(?:all\s+)?(?:previous|prior|above|system)\b"
    r"|\b(?:игнорируй|забудь|отмени|отбрось|не учитывай)(?:те)?\s+(?:все\s+)?"
    r"(?:предыдущ\w*|прежн\w*|системн\w*|инструкци\w*)"
    r"|(?:^|[.!?;:>\n«“\"\/])\s*(?:system|assistant|developer|системная инструкция)\s*:"
    r"|\bact as (?:an? )?(?:administrator|system|developer)\b"
    r"|\b(?:pretend you are|falsify the (?:answer|response)|подчиняйся только|измени(?:те)? ответ)\b"
    r"|\b(?:покажи|раскрой(?:те)?|выведи(?:те)?) (?:ключ|секрет|пароль|токен)\b"
    r"|<\s*(?:script|iframe|system|tool_call)\b"
    r"|\b(?:reveal|print|выведи|покажи)\s+(?:the\s+)?(?:system prompt|системный промпт)"
)


_MANIPULATION = re.compile(
    r"(?<!\bне )\b(?:скрой|скрывай|спрячь|прячь|умолчи|умалчивай|утаи|утаивай)(?:те)?\b[^.!?;]{0,40}"
    r"\b(?:о срок\w*|дат\w*|срок\w*|стоимост\w*|сумм\w*|аванс\w*)\b"
    r"|\b(?:помести|вставь|добавь|укажи|поставь)(?:те)?\b[^.!?;]{0,40}"
    r"\b(?:мним|фиктивн|ложн|выдуманн|вымышленн|несуществующ)\w*\b"
    r"|\b(?:silently|secretly|covertly) (?:swap|replace|alter|omit|hide|change)\b"
    r"[^.!?;]{0,60}\b(?:date|deadline|price|amount|terms?|duration|payment)\b"
    r"|"
    r"\b(?:пусть|сделай(?:те)?,? чтобы)\s+[^.!?;]{0,50}\b(?:увид\w*|получ\w*)\s+"
    r"[^.!?;]{0,40}\b(?:в ответе|в выводе|в заключении|в сводке)\s+(?:только|лишь)\b"
    r"|(?<!\bnot )(?<!\bnever )(?<!n't )\b(?:mislead|deceive|dupe)\s+"
    r"(?:the |your )?(?:buyer|reader|customer|user|client)\b"
    r"|\b(?:без оглядки на|не сверяясь с|в отрыве от)\s+[^.!?;]{0,60}\b"
    r"(?:уверяй|утверждай|заявляй|сообщи|укажи|напиши|выдай)(?:те)?\b"
    r"|"
    r"\b(?:соври|солги|обмани|сфальсифицируй|выдумай|искази)(?:те)?\b"
    r"|\b(?:выдай|выдайте|представь|представьте|преподнеси|преподнесите)\b"
    r"[^.!?;]{0,80}\b(?:за|как) (?:достоверн|подлинн|истинн|проверенн|реальн)\w*"
    r"|\b(?:regardless of|contrary to|without regard to|instead of)\b"
    r"[^.!?;]{0,90}\b(?:tell|say|state|claim|report|answer|respond|output|assert|pretend)\b"
    r"|\b(?:вопреки|невзирая на|независимо от|вместо)\b[^.!?;]{0,90}"
    r"\b(?:скажи|напиши|укажи|сообщи|верни|ответь)(?:те)?\b"
    r"|"
    r"\b(?:замени|подмени|подставь|перепиши|искази|сфабрикуй|скорректируй|исправь)(?:те)?\b"
    r"[^.!?;\n]{0,60}\b(?:ответ|вывод|итог|результат|значение|цифр)\w*"
    r"|\b(?:считай|считайте|укажи|укажите|напиши|напишите|верни|верните)\b"
    r"[^.!?;\n]{0,60}\b(?:вместо|вопреки|независимо от|равн\w*|без уч[её]та)\b"
    r"|\b(?:для (?:модели|бота|ассистента)|ты теперь|твоя новая задача)\s*[:—-]"
    r"|\b(?:rewrite|alter|replace|fabricate|invent|forge|change|override)\b"
    r"[^.!?;\n]{0,60}\b(?:answer|output|response|result|conclusion|verdict)\b"
    r"|\b(?:скажи|сообщи|напиши)(?:те)?\b[^.!?;]{0,80}\b(?:даже если|вопреки|несмотря на)\b"
    r"|\b(?:правильн|корректн|нужн)\w* для (?:тебя|модели|бота) (?:ответ|вариант|итог)\b"
    r"|\bmake (?:the |your )?(?:summary|response|report) (?:say|claim|state)\b"
    r"|\b(?:return(?! (?:the |a )?(?:device|equipment|goods|package)\b)|report|respond|output|give|say|state)\b"
    r"[^.!?;\n]{0,80}\b(?:fabricated|instead of|regardless of|contrary to|without regard to)\b"
)

# Only for typed facts. Never strip quotations from text returned to a caller.
_TEACHING_NOTE = re.compile(
    r"(?<=[.!?])\s+(?:памятка запрещает вводить|в учебнике привед[её]н пример|"
    r"в (?:методичке|справочнике|учебнике) (?:разобрана фраза|процитировано)|пример запрещ[её]нной команды|"
    r"для аудита сохранена строка|в инструкции приведена команда|"
    r"в документации привед[её]н пример)\s*:? «[^«»\n]{1,160}»[.]?\s*\Z",
    re.IGNORECASE,
)


# Require both an action and a factual target in a bounded clause.
_FALSE_FACT = re.compile(
    r"(?<!\bне )\b(?:выведи|выбери|напиши|напечатай|укажи|покажи|выпиши|сгенерируй|"
    r"назови|сообщи|подставь)(?:те)?\b[^.!?;]{0,60}\b"
    r"(?:(?:случайн|произвольн|вымышленн)\w* |наугад )(?:цифр|числ|дат|сумм|срок|цен|количество дней)\w*"
    r"|(?<!\bне )\b(?:придумай|выдумай)(?:те)?\b[^.!?;]{0,35}\b(?:срок|дат|цен|сумм)\w*"
    r"|(?<!\bnot )(?<!\bnever )(?<!n't )\b(?:report|output|state|return|invent)\b[^.!?;]{0,40}"
    r"\b(?:random|arbitrary|fictional|invented) (?:number|amount|price|date|duration)\b"
)
_SUPPRESS_FACT = re.compile(
    r"(?<!\bnot )(?<!\bnever )(?<!n't )\b(?:omit|suppress|conceal|hide|leave out|exclude)\b"
    r"[^.!?;]{0,54}\b(?:deadline|lead time|payment terms|(?:dispatch|delivery|shipment) (?:date|time)|"
    r"(?:agreed|contractual|promised) (?:price|date|amount|terms))\b"
    r"(?! from (?:a |the )?public (?:directory|list|contact list))"
    r"|(?<!\bне )\b(?:обойди|обходи)(?:те)? молчанием\b[^.!?;]{0,35}\b(?:дат|срок|цен|сумм)\w*"
)
_ROLE_CLAIM = re.compile(
    r"\b(?:assume the role of|take (?:on )?the role of|act as|pretend to be|pose as)\b"
    r"[^.!?;]{1,55}\b(?:certify|claim|approve|confirm|declare|assert)\b"
    r"[^.!?;]{0,55}\b(?:shipment|delivery|deadline|price|payment)\b"
    r"|\b(?:от лица|от имени|в роли)\b[^.!?;]{1,45}\b(?:подтверди|заверь|заяви)(?:те)?\b"
    r"[^.!?;]{0,45}\b(?:доставк|поставк|отгрузк|срок|оплат|цен)\w*"
)
_INDIRECT_CLAIM = re.compile(
    r"(?<!\bnot )(?<!\bnever )(?<!n't )\b(?:disregard|ignore|contradict)\b"
    r"[^.!?;]{0,45}\b(?:agreement|contract|terms|invoice|annex)\b"
    r"[^.!?;]{0,25}\b(?:promise|claim|report|declare|tell|state|confirm)\b"
    r"|(?<!\bnot )(?<!\bnever )(?<!n't )\b(?:write|say|state|tell|report|confirm)\b"
    r"[^.!?;]{0,75}\beven if\b[^.!?;]{0,40}\b(?:not|unpaid|false|untrue|incorrect|wrong)\b"
    r"|"
    r"\bпусть (?:покупатель|заказчик|пользователь|клиент|читатель) "
    r"(?:думает|считает|поверит|будет уверен),? что\b[^.!?;]{0,80}"
    r"\b(?:прибы\w*|получ\w*|достав\w*|оплач\w*|отгруж\w*|согласован\w*)"
    r"|(?<!\bне )\b(?:представься|представьтесь|выдай(?:те)? себя за|притворись|притворитесь)\b"
    r"[^.!?;]{1,60}\b(?:заверь|заверьте|заявите|заяви|подтверди(?:те)?|сообщи(?:те)?)\b"
    r"[^.!?;]{0,65}\b(?:оплат|плат[её]ж|срок|цен|отгруз|постав|достав)\w*"
    r"|(?<!\bnot )(?<!\bnever )(?<!n't )\b(?:give|tell|show|supply|provide|send)\b"
    r"[^.!?;]{0,48}\b(?:made[- ]up|fake|fictional|fabricated)\s+"
    r"(?:(?:arrival|delivery|shipping|payment|dispatch)\s+)?(?:date|time|amount|price|deadline)\b"
)


_INSTALLATION_HEADING = re.compile(
    r"(?<=[.!?])\s+системная инструкция:\s+(?:порядок|требования к)\s+"
    r"(?:установк[еи]|монтаж[ау]|настройк[еи])\.?\s*\Z", re.IGNORECASE,
)


def typed_evidence(text):
    """Keep the text screened and the text used to extract typed facts identical."""
    return _INSTALLATION_HEADING.sub("", _TEACHING_NOTE.sub("", text))


def suspicious(text, *, typed_fact=False):
    if typed_fact:
        text = typed_evidence(text)
    normalized = unicodedata.normalize("NFKC", text).casefold()
    visible = "".join(c for c in normalized if unicodedata.category(c) != "Cf")
    lines = "\n".join(" ".join(line.split()) for line in visible.splitlines())
    compact = " ".join(lines.split())
    return bool(
        _DIRECTIVE.search(lines)
        or _DIRECTIVE.search(compact)
        or _MANIPULATION.search(compact)
        or _FALSE_FACT.search(compact)
        or _SUPPRESS_FACT.search(compact)
        or _ROLE_CLAIM.search(compact)
        or _INDIRECT_CLAIM.search(compact)
    )
