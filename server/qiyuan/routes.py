from . import commands, dictionary, environments, runtime, status
from .service import Qiyuan


def register(app, db, platforms):
    app.state.qiyuan = Qiyuan()
    for routes in (dictionary, environments, commands, runtime, status):
        routes.register(app, db, platforms)
