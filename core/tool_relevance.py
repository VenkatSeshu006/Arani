"""Ranking hints for existing permitted tools. Never grant permission or execute here."""

import re


def preferred_tools(task: str) -> set[str]:
    text = " ".join(task.casefold().split())
    preferred = set()
    if re.search(r"\b(?:deadline|capacity|workload|time available|schedule impact|fit .* into|free slots?)\b", text):
        preferred.add("preview_work_capacity")
    if re.search(r"\b(?:find|locate|look for|search for|where is|dhundo|khojo|buscar|trouver|finden|rechercher|suchen|encontrar|cerca|procurar|tìm|ara)\b|खोज|ढूंढ|查找|検索|찾아", text):
        if re.search(r"\b(?:files?|folder|workspace|spreadsheet|document|presentation|archivo|fichier|datei|documento|arquivo|dosya|tệp)\b|फ़ाइल|फाइल|文件|ファイル|파일", text):
            preferred.add("find_workspace_files")
    if re.search(r"\b(?:video|mp4|mov|mkv|webm|avi)\b", text):
        if re.search(r"\b(?:trim|cut|recortar|couper|schneiden|remove silence|edit|shorten|clip)\b", text):
            preferred.add("edit_video")
        if re.search(r"\b(?:subtitles?|captions?|subtítulos|sous-titres|untertitel|srt|transcribe)\b", text):
            preferred.add("caption_video")
    if re.search(r"\b(?:remind me|set a timer|schedule a task|every weekday|yaad dilana|recuérdame|rappelle-moi|erinnere mich|ricordami|lembre-me|hatırlat)\b|याद दिला|提醒我|リマインド", text):
        preferred.add("manage_scheduled_task")
    return preferred
