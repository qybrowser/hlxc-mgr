def execute(job):
    params = job["params"]
    words = [w.strip() for w in params["keywords"].replace("，", ",").split(",") if w.strip()]
    if not words:
        raise ValueError("至少填写一个关键词")
    rows = []
    for line in dict.fromkeys(params["lines"].splitlines()):
        matched = [word for word in words if word.casefold() in line.casefold()]
        if matched and (not params["all"] or len(matched) == len(words)):
            rows.append({"岗位描述": line.strip(), "匹配关键词": "、".join(matched)})
    return rows
