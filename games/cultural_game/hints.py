def level(schedule, elapsed):
    return sum(elapsed >= second for second in schedule)


def next_due(game):
    i = game["hint"]
    if i < len(game["schedule"]):
        return game["started"] + game["schedule"][i]
    return game["deadline"]
