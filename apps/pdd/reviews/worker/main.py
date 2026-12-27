def execute(job):
    params = job["params"]
    return [{**job["inputs"]["order"], "来源记录": params["order"],
             "复核结果": params["status"], "备注": params["comment"]}]
