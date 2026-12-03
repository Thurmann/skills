"""Find and read a run's session transcript, and the subagents it spawned."""
import json
from pathlib import Path
import re

SPAWN_TOOLS = ('Agent', 'Task')
PREFIX = re.compile(r'^\s*(precheck|architect|tester|implementer|reviewer)\s*:', re.IGNORECASE)
# Role nouns as whole words, tried in this order. Plain verbs ("review", "implement") and
# substrings ("preview", "tests") are deliberately not roles.
NOUNS = {'tester': r'\btesters?\b', 'reviewer': r'\breviewers?\b|\breview (the|of)\b',
         'architect': r'\barchitect\b', 'implementer': r'\bimplementers?\b'}
NOT_NESTED = 1


def find_transcript(projects_root, session_id):
    """The session's JSONL under projects_root, whatever its project folder is called."""
    if not session_id or not Path(projects_root).is_dir():
        return None
    found = sorted(Path(projects_root).glob('*/' + session_id + '.jsonl'))
    return found[0] if found else None


def read_entries(path):
    entries = []
    for line in Path(path).read_text().splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def content_items(entry):
    message = entry.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    return [item for item in content or [] if isinstance(item, dict)]


def spawns(entries):
    """Subagent spawns (tool_use Agent/Task), each once even if logged in several entries."""
    found, seen = [], set()
    for entry in entries:
        for item in content_items(entry):
            arguments = item.get('input')
            if item.get('type') != 'tool_use' or item.get('name') not in SPAWN_TOOLS \
                    or not isinstance(arguments, dict):
                continue
            key = item.get('id') or id(item)
            if key not in seen:
                seen.add(key)
                found.append({'description': str(arguments.get('description') or ''),
                              'prompt': str(arguments.get('prompt') or ''),
                              'model': arguments.get('model') or None,
                              'subagent_type': arguments.get('subagent_type') or None,
                              'tool_use_id': item.get('id')})
    return found


def main_model(entries):
    """The first real model id; placeholders such as <synthetic> are skipped."""
    for entry in entries:
        message = entry.get('message')
        model = message.get('model') if isinstance(message, dict) else None
        if isinstance(model, str) and model.startswith('claude-'):
            return model
    return None


def read_metas(transcript, session_id):
    folder = Path(transcript).parent / session_id / 'subagents'
    metas = []
    for path in sorted(folder.glob('*.meta.json')):
        try:
            data = json.loads(path.read_text())
        except ValueError:
            continue
        if isinstance(data, dict):
            metas.append(data)
    return metas


def match_spawn(agents, meta):
    """The spawn a metadata file describes: by tool_use id, else by description."""
    by_id = [agent for agent in agents
             if meta.get('toolUseId') and agent['tool_use_id'] == meta['toolUseId']]
    by_text = [agent for agent in agents
               if agent['description'] == str(meta.get('description') or '')]
    return (by_id or by_text or [None])[0]


def subagents(transcript, session_id):
    """Spawns from the transcript; metadata fills in models and adds agents it did not show."""
    agents = spawns(read_entries(transcript))
    for meta in read_metas(transcript, session_id):
        if (meta.get('spawnDepth') or NOT_NESTED) > NOT_NESTED:
            continue  # Nested subagents belong to another agent's process, not the skill's.
        known = match_spawn(agents, meta)
        if known is None:
            known = {'description': str(meta.get('description') or ''), 'prompt': '',
                     'model': None, 'subagent_type': None,
                     'tool_use_id': meta.get('toolUseId')}
            agents.append(known)
        known['model'] = known['model'] or meta.get('model') or None
        known['agent_type'] = meta.get('agentType')
    return agents


def noun_role(text):
    text = re.sub(r'[-_]', ' ', text or '')
    for role, pattern in NOUNS.items():
        if re.search(pattern, text, re.IGNORECASE):
            return role
    return None


def role_of(agent):
    """The role prefix of the description, else the agent type, else a role noun in it."""
    prefix = PREFIX.match(agent.get('description') or '')
    if prefix:
        return prefix.group(1).lower()
    for kind in (agent.get('agent_type'), agent.get('subagent_type')):
        if noun_role(kind):
            return noun_role(kind)
    return noun_role(agent.get('description')) or 'other'
