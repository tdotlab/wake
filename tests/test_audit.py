"""Regression tests: git work in progress, lost evidence, stuck days, odd transcripts, vault copies, redaction.
Synthetic data only."""
import _setup  # noqa: F401
import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_claude_code import DAY, TZ, Transcript, ref
from test_hermes import add, draft_for, make_db
from wake import brain, cc_runner, cli, core, scaffold
from wake.core import Journal, day_bounds
from wake.sources.claude_code import ClaudeCodeSource
from wake.sources.hermes import HermesSource
from wake.vault import sync

REPO = Path(__file__).resolve().parents[1]
VENDOR = REPO / 'plugins' / 'wake' / 'vendor' / 'wake'


def git(cwd, *args, check=True):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], cwd=cwd,
                          capture_output=True, text=True, check=check).stdout


class TempCase(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)


class VaultGitTests(TempCase):
    def setUp(self):
        super().setUp()
        git(self.root, 'init', '--bare', '-b', 'main', 'remote.git')
        git(self.root, 'clone', 'remote.git', 'vault')
        self.vault = self.root / 'vault'
        for key, value in (('user.name', 't'), ('user.email', 't@example.com')):
            git(self.vault, 'config', key, value)
        for name in ('AGENTS.md', 'hot.md', 'note.md'):
            (self.vault / name).write_text('start\n', encoding='utf-8')
        git(self.vault, 'add', '.')
        git(self.vault, 'commit', '-m', 'init')
        git(self.vault, 'push', '-u', 'origin', 'main')

    def test_files_you_had_staged_stay_out_of_the_journal_commit(self):
        (self.vault / 'draft-letter.md').write_text('mine', encoding='utf-8')
        git(self.vault, 'add', 'draft-letter.md')
        (self.vault / 'journal').mkdir()
        (self.vault / 'journal' / 'day.md').write_text('# note', encoding='utf-8')
        ok, output = sync(self.vault, 'journal: test')
        self.assertTrue(ok, output)
        pushed = git(self.root / 'remote.git', 'show', '--stat', '--format=%s', 'main')
        self.assertIn('day.md', pushed)
        self.assertNotIn('draft-letter.md', pushed)
        self.assertTrue((self.vault / 'draft-letter.md').is_file())

    def test_a_rebase_you_are_in_the_middle_of_is_left_alone(self):
        git(self.root, 'clone', 'remote.git', 'other')
        (self.root / 'other' / 'note.md').write_text('theirs\n', encoding='utf-8')
        git(self.root / 'other', 'commit', '-am', 'theirs')
        git(self.root / 'other', 'push')
        (self.vault / 'note.md').write_text('mine\n', encoding='utf-8')
        git(self.vault, 'commit', '-am', 'mine')
        git(self.vault, 'pull', '--rebase', check=False)
        (self.vault / 'note.md').write_text('both, merged by hand\n', encoding='utf-8')

        ok, output = sync(self.vault)
        self.assertFalse(ok)
        self.assertIn('rebase is in progress', output)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(brain.main(['--vault', str(self.vault), 'sync']), 1)
        self.assertIn('in progress', out.getvalue())
        self.assertEqual((self.vault / 'note.md').read_text(encoding='utf-8'), 'both, merged by hand\n')
        self.assertTrue((self.vault / '.git' / 'rebase-merge').exists())


class HermesDayTests(TempCase):
    def setUp(self):
        super().setUp()
        self.db, self.dir = self.root / 'state.db', self.root / 'journal'
        self.vault = self.root / 'vault' / 'journal' / 'hermes'
        self.db_conn = make_db(self.db)
        self.addCleanup(self.db_conn.close)

    def message(self, mid, day, text='A fixture decision'):
        add(self.db_conn, mid, 's1', 'user', text, day_bounds(day, TZ)[0] + mid)

    def journal(self, **kw):
        return Journal(HermesSource(self.db, TZ), self.dir, vault_dir=self.vault, **kw)

    def write(self, j, today):
        task = j.prepare(today=today)
        refs = json.loads((Path(task['draft_path']).parent / 'manifest.json').read_text(encoding='utf-8'))['refs']
        Path(task['draft_path']).write_text(draft_for(task['day'], refs), encoding='utf-8')
        j.commit(task['day'], today=today)
        return task['day']

    def test_rebuilding_evidence_keeps_quotes_whose_source_is_gone(self):
        self.message(1, DAY, 'Keep the old format')
        self.message(2, DAY, 'Ship on Friday')
        self.write(self.journal(), '2026-10-23')
        note = self.dir / f'{DAY}.md'
        before = note.read_text(encoding='utf-8')
        self.db_conn.execute('DELETE FROM messages WHERE id = 1')
        self.db_conn.commit()
        self.journal().rebuild_evidence(today='2026-12-01')
        after = note.read_text(encoding='utf-8')
        self.assertIn('Keep the old format', after)
        self.assertIn('Ship on Friday', after)
        self.assertEqual(core.section(before, 'Evidence'), core.section(after, 'Evidence'))
        self.assertIn('evidence_refs: 2', after)

    def test_a_day_that_never_publishes_does_not_hold_up_the_next_ones(self):
        self.message(1, '2026-10-20')
        self.message(2, '2026-10-21')
        today = '2026-10-22'
        staged = [self.journal(start_day='2026-10-20').prepare(today=today)['day'] for _ in range(4)]
        self.assertEqual(staged, ['2026-10-20'] * 3 + ['2026-10-21'])
        self.assertEqual(self.write(self.journal(), today), '2026-10-21')
        self.assertEqual(self.write(self.journal(), today), '2026-10-20', 'still tried once the others are done')
        self.assertIsNone(self.journal().prepare(today=today))

    def test_a_vault_that_cannot_be_written_leaves_the_day_pending(self):
        self.message(1, DAY)
        self.vault.parent.mkdir(parents=True)
        self.vault.write_text('a file where the folder should be', encoding='utf-8')
        with self.assertRaises(OSError):
            self.write(self.journal(), '2026-10-23')
        self.vault.unlink()
        self.assertEqual(self.write(self.journal(), '2026-10-23'), DAY)
        self.assertTrue((self.vault / DAY[:7] / f'{DAY}.md').is_file())

    def test_your_edit_of_a_vault_note_is_kept_when_the_day_is_rewritten(self):
        self.message(1, DAY)
        self.write(self.journal(), '2026-10-23')
        copy = self.vault / DAY[:7] / f'{DAY}.md'
        copy.write_text(copy.read_text(encoding='utf-8') + '\nMy own remark\n', encoding='utf-8')
        self.message(2, DAY, 'One more thing')
        self.write(self.journal(), '2026-10-23')
        self.assertNotIn('My own remark', copy.read_text(encoding='utf-8'))
        kept = [p.read_text(encoding='utf-8') for p in (self.dir / '.revisions' / DAY).glob('*.vault.md')]
        self.assertEqual(len(kept), 1)
        self.assertIn('My own remark', kept[0])

    def test_an_unknown_time_zone_is_an_error_message(self):
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stderr(io.StringIO()) as err:
            cli.main(['journal', 'hermes', '--db', str(self.db), '--journal', str(self.dir), '--timezone', 'Mars/Base'])
        self.assertEqual(stop.exception.code, 1)
        self.assertIn('unknown time zone', err.getvalue())


class ClaudeCodeDayTests(TempCase):
    def setUp(self):
        super().setUp()
        self.projects, self.state = self.root / 'projects', self.root / 'state'
        self.start = day_bounds(DAY, TZ)[0]

    def source(self):
        return ClaudeCodeSource(self.projects, TZ)

    def test_odd_records_do_not_stop_the_journal(self):
        t = Transcript(self.projects)
        u = t.human(self.start + 60, 'Keep going')
        for odd in ([1, 2], 'text', 7):
            t.raw(odd)
        t.rec('user', self.start + 61, 'x', origin='human')
        t.rec('assistant', self.start + 62, [{'type': 'text', 'text': None}, {'type': 'tool_use', 'name': None}])
        t.raw({'type': 'user', 'uuid': 'aaaaaaaa-0', 'timestamp': 'yesterday', 'message': {'content': 'x'}})
        t.raw({'type': 'user', 'uuid': 'bbbbbbbb-0', 'timestamp': 12, 'message': 'x'})
        t.save()
        self.assertIn(ref(t, u), [m['ref'] for m in self.source().collect(DAY)['messages']])

    def test_a_missing_transcripts_folder_is_not_an_empty_day(self):
        j = Journal(self.source(), self.state, start_day=DAY)
        with self.assertRaises(FileNotFoundError):
            j.prepare(today='2026-10-23')
        self.assertFalse((self.state / '.state.json').exists())

    def test_a_key_across_the_cut_of_a_long_paste_is_redacted(self):
        t = Transcript(self.projects)
        key = 'sk-ant-' + 'k' * 60
        body = 'x' * 735 + ' ' + key + ' ' + 'y' * 5000
        t.human(self.start + 60, f'<pasted_content>{body}</pasted_content>')
        t.save()
        self.assertNotIn('kkkk', json.dumps(self.source().collect(DAY)))

    def test_a_lost_slice_does_not_become_a_note_with_a_hole(self):
        t = Transcript(self.projects)
        for i in range(40):
            t.human(self.start + 100 + i, f'prompt {i} ' + 'q' * 2000)
        t.save()
        calls = []

        def model(prompt, cwd):
            calls.append(prompt)
            if 'slice 2 of' not in prompt:
                target = prompt.split('Write to `')[1].split('`')[0] if 'Write to `' in prompt else str(Path(cwd) / 'draft.md')
                Path(target).write_text('partial', encoding='utf-8')
            return 'ok'
        logs = []
        with patch.object(cc_runner, 'SLICE_CHARS', 40000):
            ok = cc_runner.run(max_days=1, today='2026-10-23', journal=Journal(self.source(), self.state, start_day=DAY),
                               model_run=model, vault=self.root / 'none', log=logs.append)
        self.assertFalse(ok)
        self.assertTrue(any('slice 2 of' in line for line in logs), logs)
        self.assertFalse(any(p.startswith('You are merging') for p in calls))


class SmallFixTests(TempCase):
    def test_more_credential_shapes_are_redacted(self):
        a = 'a1B2' * 12
        samples = [f'sk_live_{a}', f'hf_{a}', f'npm_{a}', f'xapp-1-{a}', f'https://hooks.slack.com/services/T0/B0/{a}',
                   f'https://discord.com/api/webhooks/123/{a}', f'AWS_SECRET_ACCESS_KEY={a}', f'GITLAB_TOKEN={a}',
                   'M' + a[:24] + '.' + a[:6] + '.' + a[:30], f'"{{\\"password\\": \\"{a}\\"}}"', f'Authorization: Basic {a}',
                   f'curl -H "Bearer {a}"']
        for s in samples:
            self.assertNotIn(a[:24], core.redact(s), s)

    def test_plain_prose_about_tokens_is_not_a_credential(self):
        for s in ('Switched to bearer tokens for the API', 'Moved to bearer authentication', 'It used 4096 tokens'):
            self.assertEqual(core.redact(s), s)

    def test_links_inside_tables_are_not_dead(self):
        vault = self.root / 'vault'
        scaffold.init_vault(vault, use_git=False)
        with (vault / 'index.md').open('a', encoding='utf-8') as f:
            f.write('\n| Note |\n|---|\n| [[Profile\\|me]] |\n')
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = brain.main(['--vault', str(vault), 'lint', '--strict'])
        self.assertEqual(code, 0, out.getvalue())

    def test_installing_skills_over_their_own_source_keeps_them(self):
        vault = self.root / 'vault'
        scaffold.init_vault(vault, use_git=False)
        skills = vault / '_system' / 'skills'
        installed, skipped = scaffold.install_skills([skills], vault=vault, force=True)
        self.assertEqual((len(installed), len(skipped)), (0, 3))
        self.assertTrue((skills / 'brain' / 'SKILL.md').is_file())


@unittest.skipUnless(VENDOR.is_dir(), 'the plugin snapshot is not deployed next to these tests')
class SnapshotTests(unittest.TestCase):
    def test_files_the_plugin_does_not_change_match_the_package(self):
        for name in ('brain.py', 'cc_runner.py', 'hidden.py', 'vault.py', 'sources/claude_code.py', 'sources/hermes.py',
                     'prompts/claude_code_journal.md'):
            self.assertEqual((VENDOR / name).read_bytes(), (REPO / 'src' / 'wake' / name).read_bytes(), name)

    def test_the_plugin_refuses_a_vault_that_is_gone(self):
        import sys
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / 'state.db'
            make_db(db).close()
            gone = Path(td) / 'moved-vault'
            run = subprocess.run([sys.executable, '-m', 'wake', 'journal', 'hermes', '--db', str(db), '--journal',
                                  str(Path(td) / 'j'), '--vault', str(gone), '--no-sync'],
                                 cwd=VENDOR.parent, capture_output=True, text=True)
            self.assertEqual(run.returncode, 1, run.stdout)
            self.assertIn('is not there', run.stderr)
            self.assertFalse(gone.exists())


if __name__ == '__main__':
    unittest.main()
