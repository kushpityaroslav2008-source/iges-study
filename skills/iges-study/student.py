"""Only explicit, semester-scoped student notes. Never execute note contents."""
from profile_db import active

KINDS = {'format': 'Оформление', 'requirement': 'Требование со слов студента',
         'topic': 'Изучено', 'error': 'Повторить', 'goal': 'Цель'}


def parser(commands, subjects):
    group = commands.add_parser('profile').add_subparsers(dest='action', required=True)
    group.add_parser('show').add_argument('subject', nargs='?', choices=subjects)
    for action in ('set', 'remove'):
        p = group.add_parser(action)
        p.add_argument('subject', choices=subjects)
        p.add_argument('kind', choices=KINDS)
        if action == 'set':
            p.add_argument('value')
        else:
            p.add_argument('value', nargs='?')


def notes(db, subject=None):
    query = 'SELECT subject,kind,value FROM student_notes WHERE semester=?'
    args = [active(db)]
    if subject:
        query += ' AND subject=?'
        args.append(subject)
    return db.execute(query+' ORDER BY rowid DESC', args)


def run(db, a):
    sem = active(db)
    if a.action != 'show':
        key = (sem, a.subject, a.kind)
        value = ' '.join(a.value.split()) if a.value is not None else None
        if value is not None and not 1 <= len(value) <= 500:
            raise ValueError('Введите от 1 до 500 символов')
        delete = 'DELETE FROM student_notes WHERE semester=? AND subject=? AND kind=?'
        if a.action == 'set':
            if a.kind == 'format':
                db.execute(delete, key)
            db.execute('INSERT OR IGNORE INTO student_notes VALUES(?,?,?,?)', (*key, value))
        elif value:
            db.execute(delete+' AND value=?', (*key, value))
        else:
            if db.execute('SELECT count(*) FROM student_notes WHERE semester=? AND subject=? AND kind=?', key).fetchone()[0] > 1:
                raise ValueError('Укажите конкретную запись для удаления')
            db.execute(delete, key)
    print('Семестр', sem)
    for subject, kind, value in notes(db, a.subject):
        print(subject, KINDS[kind], value, sep=' · ')
    for source, number in db.execute('SELECT source,variant FROM choices WHERE semester=?', (sem,)):
        import study
        row = study.BY_ID.get(source)
        if row and (not a.subject or row['subject'] == a.subject):
            print(f"{row['subject']} · {source:03} · вариант {number}")
