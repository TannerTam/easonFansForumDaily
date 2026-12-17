"""Package only the public search UI and question bank for GitHub Pages."""
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / '_site'
ASSETS = ('index.html', 'styles.css', 'app.mjs', 'search.mjs')


def main():
    bank = json.loads((ROOT / 'question_bank.json').read_text(encoding='utf-8'))
    if bank.get('version') != 1 or not isinstance(bank.get('questions'), dict):
        raise ValueError('Unsupported question bank format')
    OUTPUT.mkdir(exist_ok=True)
    allowed = {*ASSETS, 'question_bank.json', '.nojekyll'}
    if any(path.name not in allowed for path in OUTPUT.iterdir()):
        raise ValueError('_site contains unexpected files; refusing to publish them')
    for asset in ASSETS:
        shutil.copyfile(ROOT / 'site' / asset, OUTPUT / asset)
    # 只发布题目、选项、判分和资料出处，不发布提交时间、累计统计或答题记录来源。
    public_bank = {'version': 1, 'questions': {}}
    for key, question in bank['questions'].items():
        raw_attempts = question['attempts']
        attempts = [{field: attempt.get(field) for field in ('options', 'answer', 'correct')}
                    for attempt in raw_attempts if isinstance(attempt.get('correct'), bool)]
        entry = {'question': question['question'], 'attempts': attempts}
        hint = question.get('answer_hint')
        if isinstance(hint, dict) and hint.get('status') == 'unverified':
            answer, source = hint.get('answer'), hint.get('source_url')
            if isinstance(answer, str) and answer.strip() and isinstance(source, str) and source.startswith('https://'):
                entry['answer_hint'] = {'answer': answer, 'source_url': source, 'status': 'unverified'}
                if not attempts:
                    # 纯资料线索也可搜索；只导出选项，不生成任何论坛判分。
                    for attempt in reversed(raw_attempts):
                        options = attempt.get('options')
                        if isinstance(options, dict) and answer in options.values():
                            entry['hint_options'] = options
                            break
        if attempts or 'hint_options' in entry:
            public_bank['questions'][key] = entry
    (OUTPUT / 'question_bank.json').write_text(
        json.dumps(public_bank, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8'
    )
    (OUTPUT / '.nojekyll').touch()
    print(f'Built {len(bank["questions"])} questions into {OUTPUT}')


if __name__ == '__main__':
    main()
