"""Cloud companion for the pinned IGES plugin. Return evidence, never guessed answers."""
import argparse
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
import re
import sys

import student
from retrieve import classify
from itertools import islice
import study
from reader import HEADER, read
from retrieve import tokens, clean

TASK = re.compile(r'(?m)^[ \t]*(\d{1,3})(?:[ \t]*\.(?!\d)\s*(?=\S)|[ \t]+(?=В треугольнике\b))')


def resolve(source, number, query):
    seen = {int(v) for v in HEADER.findall(query)}
    if number is not None:
        seen.add(number)
    if len(seen) > 1:
        raise ValueError('Несколько вариантов. Уточните номер.')
    if source is None:
        if seen:
            raise ValueError('Для варианта укажите материал через --source.')
        return None
    table = study.INDEX.get(str(source))
    if not table:
        raise ValueError('Нет таблицы вариантов для этого ID.')
    number = next(iter(seen), None)
    if number is None and study.DB.is_file():
        with closing(study.profile_db.database(study.DB)) as db:
            number = study.journal.preference(db, source)
    if number is None or str(number) not in table:
        raise ValueError('Уточните вариант для выбранного материала.')
    return number, table[str(number)]


def blocks(path, entry, number):
    if entry['tasks']:
        # The table lists task numbers, not pages. Locate anchored headings only.
        yield from read(path)
        return
    start = entry['page']
    # 015 spans two pages per variant, 016 has two variants on one page.
    count = 2 if path.stem == '015' else 1
    active = False
    for page in range(start, start + count):
        text = next(read(path, page=page))[1]
        for heading in HEADER.finditer(text):
            if active:
                yield page, text[:heading.start()]
                return
            if int(heading[1]) == number:
                active = True
                text = text[heading.end():]
                break
        if active:
            yield page, HEADER.split(text, maxsplit=1)[0]
            if HEADER.search(text):
                return


def extract(source, number, entry, task):
    row = study.BY_ID[source]
    tasks = entry['tasks']
    if task and tasks and task not in tasks:
        raise ValueError('Задача не входит в этот вариант.')
    wanted = [task] if task else tasks
    found = {}
    next_number = 1
    for page, text in blocks(study.DATA / row['file'], entry, number):
        marks = []
        for mark in TASK.finditer(text):
            # In math PDFs isolated formula values like "76 ." can look like headings.
            if not tasks and int(mark[1]) != next_number:
                continue
            marks.append(mark)
            next_number += 1
        for idx, match in enumerate(marks):
            key = int(match[1])
            if wanted and key not in wanted:
                continue
            end = marks[idx+1].start() if idx+1 < len(marks) else len(text)
            fragment = ' '.join(text[match.start():end].split())
            found.setdefault(key, []).append((page, fragment))
    if source == 55 and 72 in wanted and 72 not in found:
        raise ValueError('055, стр. 9. В таблице задача 72, в тексте «772». Сверьте номер с PDF.')
    if not found or any(len(found.get(k, [])) != 1 for k in wanted or found):
        raise ValueError('Не удалось однозначно выделить задачу. Проверьте PDF.')
    return [found[key][0] for key in wanted or found]


def evidence_subject(lines):
    """Use two distinct page hits, never catalog entries or free-form snippets."""
    hits = {}
    for line in lines:
        match = re.fullmatch(r'(\d{3}) · (.+?) · .+ · (\d+) · (?:текст|дословно|методика\?|разбор\?)', line)
        if not match:
            continue
        row = study.BY_ID.get(int(match[1]))
        if row and row['subject'] == match[2]:
            hits[match[1], match[3]] = row['subject']
        if len(hits) == 2:
            subjects = set(hits.values())
            return next(iter(subjects)) if len(subjects) == 1 else None
    return None


def infer_subject(lines):
    """Prefer consensus, then an exact full phrase from the highest ranked page."""
    consensus = evidence_subject(lines)
    if consensus:
        return consensus
    for line in lines:
        match = re.fullmatch(r'(\d{3}) · (.+?) · .+ · (\d+) · (.+)',line)
        if match:
            row = study.BY_ID.get(int(match[1]))
            if row and row['subject']==match[2] and match[4]=='дословно':
                return row['subject']
            break
    return None


GUIDES = {0:'mathematics', 17:'geodesy', 18:'english', 23:'history',
          36:'statehood', 53:'physics', 100:'chemistry'}


def formula_query(text):
    """Expand mathematical notation only for retrieval, preserving the original."""
    for pattern, topic in [(r"∫|\\int\b", "интеграл"),
                           (r"[fy]['′]|d[fy]/dx", "производная функции"),
                           (r"\blim\b", "предел функции"),
                           (r"\bdet\b", "определитель матрицы")]:
        if re.search(pattern, text):
            return f"{topic} {text}"
    return text


def method_query(query):
    text = clean(query)
    rules = [
        ('пружин.*энерг|энерг.*пружин', 'потенциальная энергия пружины'),
        ('амплитуд|гармоническ', 'гармонические колебания амплитуда начальная фаза'),
        ('брош|время полета', 'время полета под углом к горизонту высота'),
        ('раствор.*вод|вод.*раствор', 'массовая доля растворенного вещества'),
        ('гидролиз', 'гидролиз солей слабых электролитов'),
        ('скалярн', 'скалярное произведение двух векторов'),
        ('матриц|систему уравнен', 'системы линейных уравнений'),
        ('теодолит', 'работа с теодолитом'),
        ('масштаб', 'точность масштаба карты'),
        ('active voice|present simple', 'active voice tense aspect'),
        ('историческ.*познан', 'теория методология исторического познания'),
        ('развития региона', 'проект социально-экономического развития региона'),
    ]
    return next((topic for pattern,topic in rules if re.search(pattern,text)), '')


def task_type(text):
    for pattern, name in [
        ('измерени|лаборатор', 'измерения'),
        ('перевед|translate', 'перевод'),
        ('sentence|глагол|tense', 'грамматика'),
        ('график|постро', 'построение'),
        ('уравнен|решить систему', 'уравнения'),
        ('вычисл|рассчит|найти|определит|\\d+\\s*(кг|дж|м/с)', 'расчёт'),
        ('сравни|охарактериз|объясни', 'анализ'),
    ]:
        if re.search(pattern, clean(text)):
            return name
    return 'уточнить по условию'


def guidance(subject):
    for key, name in GUIDES.items():
        if study.BY_ID[key]['subject'] != subject:
            continue
        path = study.DATA.parent/'references'/'subjects'/(name+'.md')
        print('Методика предмета ·',path)
        if study.DB.exists():
            with closing(study.profile_db.database(study.DB)) as db:
                for _, kind, value in islice(student.notes(db, subject), 5):
                    print('Профиль ·',student.KINDS[kind],value)
        break


MODES = {
    'solve':'Решение с проверкой',
    'hint':'Подсказка · один следующий шаг, без ответа',
    'check':'Проверка · независимо пересчитайте и найдите первый неверный шаг',
    'explain':'Объяснение · поясните выбор закона и переходы',
    'learn':'Обучение · разберите аналог и предложите самостоятельный шаг',
}


def choose_subject(requested, lexical, evidence):
    """Explicit subject, then page evidence, then vocabulary alone."""
    from page_index import key
    if requested:
        matches = [study.BY_ID[k]['subject'] for k in GUIDES
                   if key(requested) in clean(study.BY_ID[k]['subject'])]
        if len(matches)==1:
            return matches[0]
    return evidence or lexical


def search(query, subject, brief=False):
    import page_index
    rows = study.library()
    index_errors = None

    def lookup(text, discipline, limit):
        nonlocal index_errors
        args = study.parse(['find','--subject',discipline,'--limit',str(limit),'--',text])
        with redirect_stdout(StringIO()) as output:
            index_errors = page_index.find(args, study.DATA, rows, study.DB.parent, index_errors)
        return output.getvalue().splitlines()

    def display(lines):
        for line in lines:
            if brief:
                if line.startswith(str(study.DATA)) or Path(line.removesuffix(' · OCR')).is_absolute():
                    continue
                if len(line)>155 and ' · ' not in line:
                    line = line[:152]+'…'
            print(line)

    lines = lookup(query,subject,5)
    inferred = infer_subject(lines)
    guess = classify(query)
    lexical = study.BY_ID[guess]['subject'] if guess is not None else None
    selected = choose_subject(subject,lexical,inferred)
    if inferred and lexical and lexical != inferred:
        print('По словам:',lexical,'· по страницам:',inferred,'· сверьте условие.')
    if selected:
        lines[0] = 'Предмет: ' + selected + ' | ' + lines[0].partition('| ')[2]
    guidance(selected)
    if brief:
        # Keep the header and first two sources with their snippets.
        positions = [i for i,line in enumerate(lines) if re.match(r'^(?:\d{3}|local-[a-f0-9]+) · ',line)]
        if len(positions)>2:
            lines = lines[:positions[2]]
    display(lines)
    topic = method_query(query)
    if topic and topic != clean(query):
        print('Дополнительный поиск по теме ·', topic)
        display(lookup(topic,selected or subject,2)[1:])


def run(args):
    print(MODES[args.mode])
    query = args.query
    if args.image:
        text = next(read(args.image, True, args.page, study.DB.parent), (None, ''))[1]
        query = f'{query} {text}'.strip()
        print('Сверьте OCR с изображением:', ' '.join(text.split())[:600])
    if args.task and args.source is None:
        raise ValueError('Укажите --source для номера задачи.')
    selected = resolve(args.source, args.variant, query)
    subject = args.subject
    if selected:
        number, entry = selected
        row = study.BY_ID[args.source]
        subject = row['subject']
        print(subject, '·', row['title'], '· таблица на стр.', entry['page'])
        fragments = extract(args.source, number, entry, args.task)
        for page, text in fragments:
            print(f'{args.source:03} · вариант {number} · стр. {page} · {text[:500]}')
        print('Фрагменты могут обрываться. Сверьте числа, формулы и продолжение с PDF.')
        if not args.task and len(fragments) > 1:
            print('Для поиска методики по отдельной задаче добавьте --task N.')
            return
        query = fragments[0][1]
    query = formula_query(query)
    if not set(tokens(clean(query))) and not selected:
        raise ValueError('Нужно условие или название темы.')
    print('Тип задания (подсказка) ·',task_type(query))
    print('Поиск аналогов и методики. Проверяйте совпадения по оригиналу.')
    search(query, subject, args.brief)


def configure(parser):
    parser.add_argument('query', nargs='?', default='')
    parser.add_argument('--brief',action='store_true')
    parser.add_argument('--mode',choices=MODES,default='solve')
    parser.add_argument('--image', type=Path, help='Фото или PDF')
    parser.add_argument('--page', type=study.positive, default=1)
    parser.add_argument('--source', type=int)
    parser.add_argument('--variant', type=study.positive)
    parser.add_argument('--task', type=study.positive)
    parser.add_argument('--subject', default='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    configure(parser)
    try:
        run(parser.parse_args())
    except (ValueError, RuntimeError, OSError, ImportError) as error:
        parser.error(str(error))
