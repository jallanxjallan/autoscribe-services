#!/home/jeremy/Python3.13Env/bin/python
"""Operate the production catalogue through existing Biznet sudo and Wrangler access."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import pwd
import re
import shlex
import subprocess

ACTIONS = ('promote', 'update', 'withdraw', 'restore', 'rollback')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def sql(value):
    if value is None:
        return 'NULL'
    return "'" + value.replace("'", "''") + "'"


class Terminal:
    def __init__(self, wrangler, config):
        self.wrangler = wrangler.resolve(strict=True)
        self.config = config.resolve(strict=True)

    def d1(self, statement):
        result = subprocess.check_output(
            [str(self.wrangler), 'd1', 'execute', 'autoscribe-prod', '--remote',
             '--config', str(self.config), '--json', '--command', statement], text=True, timeout=90)
        response, = json.loads(result)
        if not response['success']:
            raise RuntimeError('D1 did not confirm the operation')
        return response['results']

    def biznet(self, action, plan, revision, candidate=None, evidence=None):
        command = ['/usr/bin/sudo', '-n', '--', '/usr/local/sbin/autoscribe-plan-snapshot',
                   action, plan, revision]
        if candidate is not None:
            command.extend(['--candidate', candidate])
        if evidence is not None:
            command.extend(['--evidence', canonical(evidence)])
        return json.loads(subprocess.check_output(
            ['/usr/bin/ssh', '-oBatchMode=yes', 'biznet', shlex.join(command)], timeout=60))

    def state(self, plan_id):
        return self.d1(f"""SELECT
            (SELECT control_revision FROM dispatch_catalogue WHERE plan_id={sql(plan_id)}) AS revision,
            (SELECT label FROM dispatch_catalogue WHERE plan_id={sql(plan_id)}) AS label,
            (SELECT proposal FROM plan_operations WHERE plan_id={sql(plan_id)}
             ORDER BY rowid DESC LIMIT 1) AS operation""")[0]


def save_new(path, data):
    with path.open('x', opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(canonical(data) + '\n')
        stream.flush()
        os.fsync(stream.fileno())


def digest(proposal):
    return sha256(canonical(proposal).encode()).hexdigest()


def proposal_record(args, terminal):
    state = terminal.state(args.plan_id)
    if (args.operation in ('promote', 'restore')) != (state['revision'] is None):
        raise ValueError('Operation is incompatible with current availability')
    if args.operation == 'promote' and state['operation'] is not None:
        raise ValueError('Withdrawn plans require restore')
    if args.operation in ('update', 'rollback') and args.revision == state['revision']:
        raise ValueError('Operation requires a different revision')
    if args.operation in ('restore', 'rollback') and not terminal.d1(
        'SELECT 1 FROM plan_operations WHERE plan_id=' + sql(args.plan_id)
        + ' AND (revision=' + sql(args.revision) + ' OR previous_revision=' + sql(args.revision) + ') LIMIT 1'
    ):
        raise ValueError('Revision has no prior production approval record')
    if args.operation == 'withdraw':
        if args.revision != state['revision']:
            raise ValueError('Withdrawal must name the currently published revision')
        evidence = dict(label=state['label'] or args.plan_id)
    else:
        evidence = terminal.biznet('validate', args.plan_id, args.revision, args.candidate)
    proposal = dict(operation=args.operation, plan_id=args.plan_id, revision=args.revision,
                    previous_revision=state['revision'], previous_operation=state['operation'],
                    evidence=evidence, candidate=args.candidate)
    save_new(args.file, proposal)
    return dict(digest=digest(proposal), proposal=proposal)


def apply(args, terminal):
    proposal = json.loads(args.file.read_text())
    identity = digest(proposal)
    if args.approve != identity:
        raise ValueError('Approval must equal the reviewed proposal digest')
    plan = proposal['plan_id']
    revision = proposal['revision']
    operation = proposal['operation']
    evidence = proposal['evidence']
    pending = args.file.with_name(args.file.name + '.pending')
    complete = args.file.with_name(args.file.name + '.complete')
    approval = pwd.getpwuid(os.getuid()).pw_name
    if complete.exists():
        return json.loads(complete.read_text())
    if pending.exists():
        record = json.loads(pending.read_text())
        if record != dict(digest=identity, approved_by=approval):
            raise ValueError('Pending operation approval differs')
    else:
        save_new(pending, dict(digest=identity, approved_by=approval))

    operation_sql = f'SELECT proposal FROM plan_operations WHERE proposal={sql(identity)}'
    if not terminal.d1(operation_sql):
        state = terminal.state(plan)
        if (state['revision'], state['operation']) != (proposal['previous_revision'], proposal['previous_operation']):
            raise ValueError('Stale proposal')
        if operation != 'withdraw':
            if terminal.biznet('prepare', plan, revision, proposal['candidate'], evidence) != evidence:
                raise ValueError('Materialisation differs from approval')
            if terminal.biznet('ready', plan, revision) != evidence:
                raise ValueError('Biznet readiness differs from approval')
        values = (identity, operation, plan, proposal['previous_revision'], revision,
                  proposal['previous_operation'], evidence['label'], approval, canonical(evidence))
        terminal.d1('INSERT INTO plan_operations(proposal,operation,plan_id,previous_revision,revision,'
                    'previous_operation,label,approval,evidence) VALUES(' + ','.join(map(sql, values)) + ')')
    if not terminal.d1(operation_sql):
        raise RuntimeError('Publication remains unconfirmed')
    if operation != 'withdraw' and terminal.biznet('ready', plan, revision) != evidence:
        raise ValueError('Published operation requires reconciliation with Biznet')
    state = terminal.state(plan)
    if state['operation'] == identity and state['revision'] != (None if operation == 'withdraw' else revision):
        raise ValueError('Published operation disagrees with production catalogue')
    result = dict(published=identity, production=state)
    save_new(complete, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wrangler', type=Path, default=Path.home() / '.local/bin/wrangler')
    parser.add_argument('--config', type=Path, required=True)
    actions = parser.add_subparsers(dest='action', required=True)
    for name in ('production', 'history'):
        actions.add_parser(name)
    for name in ('authored', 'diff', 'validate', 'propose'):
        action = actions.add_parser(name)
        action.add_argument('plan_id')
        action.add_argument('revision')
        action.add_argument('--candidate', required=name in ('authored', 'diff'))
        if name == 'propose':
            action.add_argument('operation', choices=ACTIONS)
            action.add_argument('file', type=Path)
    for name in ('inspect', 'apply'):
        action = actions.add_parser(name)
        action.add_argument('file', type=Path)
        if name == 'apply':
            action.add_argument('--approve', required=True)
    args = parser.parse_args()
    terminal = Terminal(args.wrangler, args.config)
    if args.action == 'production':
        result = terminal.d1('SELECT * FROM dispatch_catalogue ORDER BY plan_id')
    elif args.action == 'history':
        result = terminal.d1('SELECT * FROM plan_operations ORDER BY rowid DESC')
    elif args.action == 'inspect':
        proposal = json.loads(args.file.read_text())
        pending = args.file.with_name(args.file.name + '.pending')
        complete = args.file.with_name(args.file.name + '.complete')
        result = dict(digest=digest(proposal), proposal=proposal,
                      status='complete' if complete.exists() else 'pending' if pending.exists() else 'proposed',
                      publication=terminal.d1(f'SELECT * FROM plan_operations WHERE proposal={sql(digest(proposal))}'))
    elif args.action == 'apply':
        result = apply(args, terminal)
    else:
        if not re.fullmatch(r'[a-z][a-z0-9]*(?:-[a-z0-9]+)*', args.plan_id) or not re.fullmatch(r'[a-f0-9]{40}', args.revision):
            parser.error('Expected a canonical Plan ID and full Control commit')
        if args.candidate is not None and not Path(args.candidate).is_absolute():
            parser.error('Candidate must be an absolute path on Biznet')
        if args.action == 'propose':
            result = proposal_record(args, terminal)
        elif args.action == 'diff':
            state = terminal.state(args.plan_id)
            before = terminal.biznet('graph', args.plan_id, state['revision']) if state['revision'] else None
            after = terminal.biznet('graph', args.plan_id, args.revision, args.candidate)
            result = dict(production=before, authored=after)
        else:
            result = terminal.biznet('catalogue' if args.action == 'authored' else 'validate',
                                     args.plan_id, args.revision, args.candidate)
    print(canonical(result))


if __name__ == '__main__':
    main()
