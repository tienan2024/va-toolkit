"""Resolve VM 4.4 detection sources from execution edges AND data subscriptions."""
from collections import defaultdict
import re

# These SDK modules expose a string[] ClassName. ClassLabel can be an int[].
DETECTORS = frozenset({
    'IMVSCnnDetectModu', 'IMVSCnnDetectModuC', 'IMVSCnnFlawModu', 'IMVSCnnFlawModuC',
    'IMVSCnnFastFlawModu', 'IMVSCnnInstanceSegmentModu', 'IMVSCnnInstanceSegmentModuC',
    'IMVSCnnClassifyModu', 'IMVSCnnClassifyModuC',
})


def relations(server):
    for node in server.findall('./ModulesInfo/ModuleSubscribe/Subscribe'):
        yield tuple(re.split(r'\s+\.\s+', node.get('Relation', '').strip()))


def upstream(graph, start):
    seen = set()
    stack = [start]
    while stack:
        item = stack.pop()
        if item not in seen:
            seen.add(item)
            stack.extend(graph.get(item, ()))
    return seen


def detect_routes(server, modules, owners, script):
    """Find a unique IfModule for each detector upstream of this exact script."""
    target = script['id']
    members = {i for i in modules if owners.get(i) == script['flow_id'] and i.isdecimal()}
    def enabled(i):
        return modules[i].get('EnableModule', '1') not in ('0', 'false', 'False')

    detector_ids = {i for i in members if modules[i].get('Name') in DETECTORS}
    detectors = sorted(detector_ids, key=int)
    if not detectors:
        return []
    parents = defaultdict(set)
    for node in server.findall('./ModulesInfo/ModuleCommonConnect/Module'):
        i = node.get('Index')
        if i in members:
            for edge in node.findall('./FollowingModules/Following'):
                if edge.get('Index') in members:
                    parents[edge.get('Index')].add(i)
            for edge in node.findall('./FrontModules/Front'):
                if edge.get('Index') in members:
                    parents[i].add(edge.get('Index'))
    before = upstream(parents, target)
    inputs = {p['name']: p for p in script['inputs']}
    subscriptions = defaultdict(list)
    dependencies = defaultdict(set)
    for row in relations(server):
        if len(row) < 4:
            continue
        dst, port, src, output = row[:4]
        if dst == target:
            subscriptions[port.strip('%')].append(row)
        if dst in members:
            dependencies[dst].add(src)

    candidates = defaultdict(list)
    for judge in before:
        if modules[judge].get('Name') != 'IfModule' or not enabled(judge):
            continue
        # A shared verdict cannot tell us which detector failed. Exclude it.
        evidence = dependencies[judge] & detector_ids
        if not dependencies[judge]:
            evidence = parents[judge] & detector_ids
        if len(evidence) == 1:
            ai = next(iter(evidence))
            if ai in upstream(parents, judge):
                candidates[ai].append(judge)

    def bound(src, output):
        return [name for name, rows in subscriptions.items()
                if any(r[2:4] == (src, output) for r in rows)]

    def display(i):
        return modules[i].get('DisplayName') or modules[i]['Name']

    routes = []
    names = set()
    for ai in detectors:
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', display(ai)).strip()[:65] or 'AI'
        if name in names or name == '全部来源':
            name += ' #' + ai
        names.add(name)
        route = dict(id=ai, name=name, issue='', pending=[])
        routes.append(route)
        if not enabled(ai) or ai not in before:
            route['issue'] = '模块已停用' if not enabled(ai) else '不在所选脚本上游'
            continue
        choices = candidates[ai]
        linked = [j for j in choices if bound(j, 'NIfResult')]
        if len(linked or choices) != 1:
            route['issue'] = '多个下游判断，请核对' if choices else '缺少独立下游判断或执行连线'
            continue
        judge = (linked or choices)[0]
        route.update(judge=judge, judge_name=display(judge))
        for field, src, output, kind in [('labels', ai, 'ClassName', 'string'),
                                          ('result', judge, 'NIfResult', 'int')]:
            matches = bound(src, output)
            if not matches:
                continue
            port = matches[0]
            data = inputs.get(port, {})
            if (len(matches) != 1 or len(subscriptions[port]) != 1 or data.get('type') != kind
                    or (kind == 'int' and data.get('array'))
                    or (kind == 'string' and subscriptions[port][0][4:] != ('0','0','All','1'))):
                route['issue'] = '请核对已有订阅 ' + port + ' 的类型、来源或数组索引'
                break
            route[field] = port

    # Reserve previously wired channels before assigning names to new ones.
    used = {p['name'] for p in script['outputs']}
    valid = [r for r in routes if not r['issue']]
    def priority(route):
        existing = [route.get(k, '') for k in ('result','labels')]
        return (not bool({'aiResult','Label_name'}.intersection(existing)), -sum(map(bool, existing)))
    for route in sorted(valid, key=priority):
        if used & {route.get('labels'), route.get('result')}:
            route['issue'] = '输入已关联其他检测'
            continue
        suffixes = [re.fullmatch(r'(?:aiResult|Label_name)(_?\d*)', route.get(k,''), re.I)
                    for k in ('result', 'labels')]
        suffix = next((m[1] for m in suffixes if m), None)
        options = [suffix] if suffix is not None else [''] + [str(n) for n in range(2, 33)]
        for number in options:
            pair = {'result': route.get('result', 'aiResult' + number),
                    'labels': route.get('labels', 'Label_name' + number)}
            if any(v in used or (k not in route and v in subscriptions)
                   for k,v in pair.items()):
                continue
            if any(v in inputs and (inputs[v]['type'] != ('int' if k=='result' else 'string')
                                    or (k == 'result' and inputs[v].get('array')))
                   for k,v in pair.items()):
                continue
            for field, src, output in [('result', route['judge'], 'NIfResult'),
                                       ('labels', route['id'], 'ClassName')]:
                if field not in route:
                    route['pending'].append(dict(port=pair[field], src=src, output=output))
            route.update(pair)
            used.update(pair.values())
            break
        else:
            route['issue'] = '端口已占用或类型不兼容'
    return sorted(routes, key=priority)


def route_channels(module):
    return [dict(name=r['name'], result=r['result'], labels=r['labels'], enabled=True)
            for r in module.get('ai_routes', ()) if not r['issue']]


def proposed_bindings(module, sources):
    """Only propose exact pairs present in the reviewed configuration."""
    active = {(s['result'], s['labels']) for s in sources if s['enabled']}
    return [entry for r in module.get('ai_routes', ()) if not r['issue']
            and (r['result'], r['labels']) in active for entry in r['pending']]
