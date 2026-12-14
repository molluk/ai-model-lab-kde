"""Read-only projection of saved DreamTeam rosters for the Qt workspace."""


def project(snapshot, library, resolve, language='ru'):
    """Use the existing resolver, preserve order/duplicates, expose only display fields.

    A missing library is unknown, not an empty installed library. Configured
    model names are not evidence of runtime availability or model readiness.
    """
    installed = None if library is None else {
        row['name'] for row in library['library']
        if isinstance(row, dict) and isinstance(row.get('name'), str) and not row.get('error')
    }
    teams = snapshot['teams']
    if len(teams) > 200:
        raise ValueError('Too many saved teams for overview (limit 200)')
    cache = {}
    result = []
    for team in teams:
        names = team['roles']
        if not isinstance(names, list) or not 1 <= len(names) <= 200:
            raise ValueError('Invalid saved team roster')
        members = []
        for name in names:
            if name not in cache:
                cache[name] = resolve(snapshot, {'name': team['name'], 'roles': [name]})
            resolved = cache[name]
            row = {'name': name, 'model': None, 'skills': [], 'missing_skills': None,
                   'status': 'missing', 'resolved': False}
            if resolved['hidden']:
                row['status'] = 'hidden'
            elif len(resolved['roles']) == 1:
                role = resolved['roles'][0]
                skills = list(dict.fromkeys(role.get('skills', [])))
                missing = None if installed is None else [s for s in skills if s not in installed]
                row.update(name=role['name'].get(language) or role['key'],
                           model=role.get('model') or None, skills=skills, missing_skills=missing,
                           status='configured', resolved=True)
            members.append(row)
        result.append({'name': team['name'], 'members': members})
    return {'teams': result, 'library_checked': installed is not None}


def collect(language):
    """Explicit local read; never start DreamTeam or change its settings."""
    import skill_manager

    snapshot = skill_manager.team_snapshot()
    try:
        library = skill_manager.library()
    except Exception:
        library = None
    return project(snapshot, library, skill_manager.resolve_team, language)
