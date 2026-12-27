import csv
from decimal import Decimal
from io import StringIO


def execute(job):
    params = job["params"]
    orders = {}
    for line in csv.reader(StringIO(params["lines"].replace("，", ","))):
        if not line:
            continue
        if len(line) != 2 or not line[0].strip():
            raise ValueError("每行应填写订单号,金额")
        number = line[0].strip()
        amount = Decimal(line[1].strip())
        if not amount.is_finite() or not 0 <= amount < 10**12 or amount != amount.quantize(Decimal(".01")):
            raise ValueError("订单金额无效")
        if number in orders and orders[number]["金额"] != f"{amount:.2f}":
            raise ValueError("同一订单号出现不同金额")
        orders[number] = {"订单号": number, "金额": f"{amount:.2f}",
                          "重点核对": "是" if amount >= params["threshold"] else "否"}
    if not orders:
        raise ValueError("没有有效订单")
    return list(orders.values())
