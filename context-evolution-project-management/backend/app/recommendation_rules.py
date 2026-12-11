"""Deterministic recommendations derived only from saved analysis evidence."""
RULE_CODE = 'sustained_timeliness_decline'
RULE_VERSION = '1'
TITLE = 'Перевірити причини зниження своєчасності та узгодити коригувальні дії'
STEPS = ['Переглянути несвоєчасні завдання цього періоду', 'Уточнити зафіксовані перешкоди й залежності', 'Обговорити з командою потребу в коригувальних діях']


def number(value):
    return f'{value * 100:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


def generate(result, parameters, project_name, run_id, result_id, controlled=False):
    if not result.get('signal'):
        return None
    evidence = {key: result[key] for key in ('period', 'contexts', 'context_id', 'n_on_time', 'n_eligible', 'x', 'theta_previous', 'deviation', 'streak')}
    if controlled:
        evidence.update({'baseline': result['baseline'], 'baseline_previous': result['baseline_previous'], 'applied_decisions': result['applied_decisions'], 'agreement': result['agreement']})
    evidence.update({'delta': parameters['delta'], 'k': parameters['k'], 'run_id': run_id, 'result_id': result_id, 'project_name': project_name, 'tasks': [t for t in result['tasks'] if t['eligible'] and t['on_time'] is False]})
    period = result['period']; contexts = result['contexts']
    context = ', '.join(f"версія {c['version']} ({c['stage']})" for c in contexts) or 'невідомий'
    explanation = (f"Проєкт: {project_name}. Період: {period['name']} ({period['start_date']} — {period['end_date']}). Контекст: {context}. "
                   f"Своєчасно виконано {result['n_on_time']} із {result['n_eligible']} завдань — {number(result['x'])}%. "
                   + (f"Контрольна база B для порівняння — {number(result['baseline'])}%. " if controlled else f"Попередній адаптивний показник — {number(result['theta_previous'])}%. ") +
                   f"Відхилення становить {number(result['deviation'])} в. п. за порогу {number(parameters['delta'])} в. п. "
                   f"Серія несприятливих відхилень — {result['streak']} періоди за необхідних {parameters['k']}. Причину потрібно уточнити.")
    return {'title': TITLE, 'explanation': explanation, 'steps': STEPS, 'evidence': evidence}
