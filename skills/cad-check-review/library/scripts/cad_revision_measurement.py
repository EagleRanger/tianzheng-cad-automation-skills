"""Measure one accepted CAD revision through the original independent sign-off."""
import hashlib
import json
import math
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


FIELDS = ('input_tokens', 'cached_input_tokens', 'output_tokens',
          'reasoning_output_tokens', 'total_tokens')
METRIC = 'accepted_request_to_same_version_independent_pass_v1'
SIGNED_TIME = 'verified_review_signed_at'
PUBLISHED_TIME = 'review_publication_proxy'


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def json_key(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def identity(value):
    return hashlib.sha256(json_key(value).encode('utf-8')).hexdigest()


def comparison_scope(value):
    """Describe equivalent work without request prose, drawing IDs or evidence paths."""
    labels = ('drawing_type', 'engineering_role', 'review_scope')
    if not isinstance(value, dict) or not all(isinstance(value.get(k),str) and value[k].strip() for k in labels):
        return None
    quantities = value.get('affected_units')
    deliverables = value.get('deliverables')
    if (not isinstance(quantities,dict) or not quantities or not all(
            isinstance(unit,str) and unit.strip() and type(count) is int and count > 0 for unit,count in quantities.items())
            or not isinstance(deliverables,list) or not deliverables or not all(isinstance(s,str) and s.strip() for s in deliverables)):
        return None
    units = {unit.strip():count for unit,count in quantities.items()}
    if len(units) != len(quantities):
        return None
    return {**{key:value[key].strip() for key in labels}, 'affected_units':units,
            'deliverables':sorted({item.strip() for item in deliverables})}


def native_cursor(thread, database=None):
    database = database or Path.home()/'.codex/state_5.sqlite'
    try:
        with closing(sqlite3.connect(database.as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
            row = db.execute('SELECT rollout_path,model_provider FROM threads WHERE id=?', (thread,)).fetchone()
        if not row or not row[0]:
            return None
        path = Path(row[0])
        with path.open('rb') as stream:
            meta = json.loads(stream.readline(1024 * 1024))
            stat = os.fstat(stream.fileno())
            if meta.get('type') != 'session_meta' or meta.get('payload', {}).get('id') != thread:
                return None
            return {'path':str(path), 'file_id':[stat.st_dev,stat.st_ino],
                    'offset':stat.st_size, 'provider':row[1] or 'unknown',
                    'created':meta['payload'].get('timestamp'), 'parent':meta['payload'].get('parent_thread_id')}
    except (OSError, sqlite3.Error, ValueError):
        return None


def schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS revision_measurement (
        batch_id TEXT PRIMARY KEY, request_id TEXT NOT NULL, node TEXT NOT NULL,
        stream TEXT NOT NULL, input_sha256 TEXT NOT NULL, scope TEXT NOT NULL,
        accepted TEXT NOT NULL, acceptance TEXT NOT NULL, executor TEXT NOT NULL, reviewer TEXT NOT NULL, manager TEXT,
        cursors TEXT NOT NULL, signed TEXT, result_sha256 TEXT, review_sha256 TEXT,
        result TEXT, intake_comparison TEXT)''')
    if 'intake_comparison' not in {row[1] for row in db.execute('PRAGMA table_info(revision_measurement)')}:
        db.execute('ALTER TABLE revision_measurement ADD COLUMN intake_comparison TEXT')


def begin(path, packet, reviewer, *, acceptance='received_business_request', cursor=native_cursor, now=utc_now,
          batch_prefix='ytx-revision-'):
    request, node, stream, start_version = (packet['request_id'], packet['node'],
                                           packet.get('workstream', 'main'), packet['input_version'])
    if not request or not re.fullmatch(r'[0-9a-f]{64}', start_version):
        raise ValueError('返修计量需要原请求号与实际起始保存版')
    executor = packet['target_thread_id']
    manager = packet.get('source_thread_id')
    if executor == reviewer:
        raise ValueError('返修计量须区分原执行与独立校审')
    scope = identity([node, stream, packet.get('issue'), packet.get('evidence', [])])
    planned = comparison_scope(packet.get('comparison_scope'))
    batch = batch_prefix + identity([request, node, stream, start_version])
    accepted = now()
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        schema(db)
        if acceptance == 'initial_plan_commit':
            prior_handoffs = db.execute('''SELECT batch_id FROM revision_measurement WHERE node=? AND stream=?
                AND executor=? AND input_sha256=? AND signed IS NULL AND acceptance='received_business_request'
                AND batch_id<>? ORDER BY accepted''', (node,stream,executor,start_version,batch)).fetchall()
            if prior_handoffs:
                return {'status':'link_existing_intake','candidate_batch_ids':[item[0] for item in prior_handoffs]}
        prior = db.execute('SELECT scope,accepted,executor,reviewer,acceptance,manager FROM revision_measurement WHERE batch_id=?',
                           (batch,)).fetchone()
        if prior is None:
            starts = {thread:cursor(thread) for thread in (executor,reviewer,manager) if thread}
            db.execute('''INSERT OR IGNORE INTO revision_measurement
                (batch_id,request_id,node,stream,input_sha256,scope,accepted,acceptance,executor,reviewer,manager,cursors,intake_comparison)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (batch,request,node,stream,start_version,scope,accepted,acceptance,executor,reviewer,manager,json_key(starts),
                 json_key(planned) if planned else None))
            prior = db.execute('SELECT scope,accepted,executor,reviewer,acceptance,manager FROM revision_measurement WHERE batch_id=?',
                               (batch,)).fetchone()
        if (prior[2],prior[3],prior[5]) != (executor,reviewer,manager) or (prior[0] != scope and acceptance != 'initial_plan_commit'):
            raise ValueError('同原请求的范围或角色已变更，无法合并计量')
    return {'status':'accepted','batch_id':batch,'accepted_utc':prior[1],'acceptance':prior[4]}


def review_versions_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS revision_review_version (
        version TEXT NOT NULL, batch_id TEXT NOT NULL, PRIMARY KEY(version,batch_id))''')


def linked_review_batches(db, node, version):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='revision_review_version'").fetchone():
        return []
    return db.execute('''SELECT revision_measurement.* FROM revision_review_version
        JOIN revision_measurement USING(batch_id) WHERE node=? AND version=?''', (node,version)).fetchall()


def bind_review_version(path, packet, observation):
    """Associate one authenticated formal submission with its already accepted work."""
    if not path.is_file():
        return {'status':'no_intake_binding'}
    submitted = packet['input_version']
    source_version = observation.get('initial_saved_version') if (
        observation.get('status') == 'recorded' and observation.get('saved_version') == submitted) else None
    plan_id = (packet.get('drawing_plan_ref') or {}).get('task_id')
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='revision_measurement'").fetchone():
            return {'status':'no_intake_binding'}
        review_versions_schema(db)
        active = db.execute('''SELECT batch_id,request_id,
            (input_sha256=? OR batch_id IN (SELECT batch_id FROM revision_review_version WHERE version=?)) AS from_lineage
            FROM revision_measurement WHERE node=? AND stream=? AND executor=? AND reviewer=? AND signed IS NULL''',
            (source_version,source_version,packet['node'],packet.get('workstream','main'),packet['source_thread_id'],
             packet['target_thread_id'])).fetchall()
        prior = linked_review_batches(db,packet['node'],submitted)
        by_request = {item['batch_id'] for item in active if item['request_id'] in (packet.get('request_id'),plan_id)}
        by_lineage = {item['batch_id'] for item in active if item['from_lineage']}
        if by_request and by_lineage and not by_request & by_lineage:
            return {'status':'ambiguous_intake_binding'}
        ids = (by_request or by_lineage) | {item['batch_id'] for item in prior}
        if len(ids) != 1:
            return {'status':'ambiguous_intake_binding' if ids else 'no_intake_binding'}
        batch = ids.pop()
        db.execute('INSERT OR IGNORE INTO revision_review_version VALUES(?,?)',(submitted,batch))
    return {'status':'review_version_bound','batch_id':batch,'submitted_sha256':submitted}


def normalized(usage):
    if not isinstance(usage, dict):
        return None
    values = [usage.get(field) for field in FIELDS]
    if not all(type(value) is int and value >= 0 for value in values):
        return None
    inputs,cached,outputs,reasoning,total = values
    if cached <= inputs and reasoning <= outputs and total == inputs + outputs:
        return dict(zip(FIELDS, values))
    return None


def native_responses(thread, start, end, accepted, signed):
    if not start or not end or any(start[key] != end[key] for key in ('path','file_id')):
        return {}, 'missing_or_rebound_native_rollout'
    if end['offset'] < start['offset']:
        return {}, 'native_rollout_rewritten'
    responses = {}
    efforts = {}
    provider_changed = start['provider'] != end['provider']
    unknown = 'native_provider_changed' if provider_changed else (
        'native_capture_started_after_acceptance' if start.get('late_capture') else None)
    try:
        with Path(end['path']).open('rb') as stream:
            stat = os.fstat(stream.fileno())
            if [stat.st_dev,stat.st_ino] != end['file_id'] or stat.st_size < end['offset']:
                return {}, 'native_rollout_rewritten'
            offset = start['offset']
            if offset:
                stream.seek(offset-1)
                if stream.read(1) != b'\n':
                    stream.readline(end['offset']-offset)
                    unknown = 'partial_native_record_at_acceptance'
            while stream.tell() < end['offset']:
                line = stream.readline(min(1024 * 1024, end['offset']-stream.tell()))
                if not line:
                    return responses, 'native_rollout_rewritten'
                relevant = b'"token_usage_record"' in line[:160]
                context = b'"turn_context"' in line[:160]
                if not line.endswith(b'\n'):
                    if relevant:
                        unknown = 'truncated_native_usage_record'
                    while line and not line.endswith(b'\n') and stream.tell() < end['offset']:
                        line = stream.readline(min(1024 * 1024, end['offset']-stream.tell()))
                    continue
                if not relevant and not context:
                    continue
                try:
                    item = json.loads(line)
                    if item.get("type")=="turn_context":
                        ctx=item.get("payload") or {}
                        turn=ctx.get("turn_id")
                        value=ctx.get("reasoning_effort") or ctx.get("effort")
                        if turn and ctx.get("model") and isinstance(value,str) and value.strip():
                            efforts[turn,ctx["model"]]=value
                        continue
                    stamp = datetime.fromisoformat(item['timestamp'])
                    if item['type'] != 'token_usage_record' or not accepted <= stamp <= signed:
                        continue
                    row = item['payload']
                    if row['thread_id'] != thread:
                        continue
                    key, model = row['response_id'], row['model']
                    usage = normalized(row.get('usage'))
                    if not usage or not isinstance(key,str) or not key or not isinstance(model,str) or not model:
                        raise ValueError('missing response identity, model or usage')
                    effort = row.get("reasoning_effort") or row.get("effort") or efforts.get((row.get("turn_id"),model))
                    if not isinstance(effort,str) or not effort.strip():
                        effort=None
                    result = ('unknown' if provider_changed else end['provider'],model,usage,effort)
                    if key in responses and responses[key] != result:
                        unknown = 'conflicting_response_receipt'
                    else:
                        responses[key] = result
                except (KeyError, ValueError, TypeError):
                    unknown = 'invalid_native_usage_record'
    except OSError:
        return responses, 'native_rollout_read_error'
    return responses, unknown or (None if responses else 'no_per_response_receipts')


def measure_tokens(db, row, signed, cursor, external_models, delegates):
    starts = json.loads(row['cursors'])
    accepted, cutoff = datetime.fromisoformat(row['accepted']), datetime.fromisoformat(signed)
    roles, responses, attribution = {}, {}, {}
    for role in ('executor','reviewer','manager'):
        thread = row[role]
        if not thread:
            roles[role] = 'missing_registered_role'
            continue
        overlap = db.execute('''SELECT 1 FROM revision_measurement WHERE batch_id<>?
            AND (executor=? OR reviewer=? OR manager=?) AND accepted<? AND (signed IS NULL OR signed>?) LIMIT 1''',
            (row['batch_id'],thread,thread,thread,signed,row['accepted'])).fetchone()
        if overlap:
            roles[role] = 'overlapping_revision_on_role_thread'
            continue
        found, problem = native_responses(thread, starts.get(thread), cursor(thread), accepted, cutoff)
        roles[role] = problem or 'observed'
        for key,result in found.items():
            if key in responses and responses[key] != result:
                roles[role] = 'conflicting_response_receipt'
            else:
                responses[key] = result
                attribution.setdefault(key,role)
    for thread in delegates:
        end = cursor(thread)
        if (thread in starts or not end or not end.get('created') or end.get('parent') not in starts
                or not accepted <= datetime.fromisoformat(end['created']) <= cutoff):
            roles['delegated:'+thread] = 'unbound_native_child'
            continue
        claimed = db.execute('SELECT batch_id FROM revision_delegate WHERE thread=?',(thread,)).fetchone()
        if claimed and claimed[0] != row['batch_id']:
            roles['delegated:'+thread] = 'child_already_bound_to_another_batch'
            continue
        found, problem = native_responses(thread, {**end,'offset':0}, end, accepted, cutoff)
        db.execute('INSERT OR IGNORE INTO revision_delegate VALUES(?,?)',(thread,row['batch_id']))
        roles['delegated:'+thread] = problem or 'observed'
        for key,result in found.items():
            if key in responses and responses[key] != result:
                roles['delegated:'+thread] = 'conflicting_response_receipt'
            else:
                responses[key] = result
                attribution.setdefault(key,"delegate")
    totals = {}
    detail = {}
    for response,(provider, model, usage, effort) in responses.items():
        group=detail.setdefault((attribution[response],provider,model,effort),
                                {field:0 for field in (*FIELDS,"responses")})
        group["responses"]+=1
        for field,value in usage.items():
            group[field]+=value
        summary = totals.setdefault((provider,model), {field:0 for field in (*FIELDS,'responses')})
        for field,value in usage.items():
            summary[field] += value
        summary['responses'] += 1
    groups = [{'provider':provider,'model':model,**values}
              for (provider,model),values in sorted(totals.items())]
    groups.extend({'provider':provider,'model':model,'status':'unknown',
                   'reason':'no_batch_bound_usage_receipt', **dict.fromkeys(FIELDS)}
                  for provider,model in external_models)
    covered = all(value == 'observed' for value in roles.values()) and not external_models
    measured = [item['total_tokens'] for item in groups if item['total_tokens'] is not None]
    return {'status':'observed_role_windows' if covered else 'partial_or_unknown',
            'scope':'accepted_to_signoff_on_registered_executor_reviewer_manager_and_bound_delegates',
            'by_model':groups, 'role_coverage':roles,
            'by_role_model_effort':[dict(role=k[0],provider=k[1],model=k[2],effort=k[3],**v)
                                    for k,v in detail.items()],
            'observed_total_tokens':sum(measured) if measured else None, 'whole_project_total_tokens':None,
            'coverage_limit':'unattributed_parallel_work_or_unlisted_delegates_and_shared_development_unknown'}


def compare(db, row, result, baseline_id):
    profile = result['comparison_scope_key']
    if not profile:
        return {'status':'no_same_scope_baseline','reason':result['comparison_scope_status']}
    if result['timing_basis'] != SIGNED_TIME:
        return {'status':'no_same_scope_baseline','reason':'review_signed_at_unverified'}
    if baseline_id is not None and (not isinstance(baseline_id,str) or not baseline_id.strip()):
        return {'status':'no_same_scope_baseline','reason':'invalid_baseline_id'}
    baseline = db.execute('''SELECT batch_id,result FROM revision_measurement
        WHERE batch_id<>? AND stream=? AND acceptance=? AND signed<=? AND result IS NOT NULL
        AND json_extract(result,'$.metric')=? AND json_extract(result,'$.timing_basis')=?
        AND json_extract(result,'$.comparison_scope_key')=?
        AND json_extract(result,'$.total_wall_ms')>0 AND (? IS NULL OR batch_id=?)
        ORDER BY signed DESC,batch_id LIMIT 1''',
        (row['batch_id'],row['stream'],row['acceptance'],row['accepted'],result['metric'],SIGNED_TIME,profile,
         baseline_id,baseline_id)).fetchone()
    if not baseline:
        return {'status':'no_same_scope_baseline',
                'reason':'named_baseline_unavailable_or_incomparable' if baseline_id else 'no_prior_signed_comparable_batch'}
    old = json.loads(baseline['result'])
    old_ms, new_ms = old['total_wall_ms'], result['total_wall_ms']
    compared = {'status':'same_scope_measured', 'baseline_batch_id':baseline['batch_id'], 'baseline_wall_ms':old_ms,
                'baseline_selection':'named_prior_batch' if baseline_id else 'latest_prior_comparable_signed_batch',
                'elapsed_reduction_pct':round(100*(old_ms-new_ms)/old_ms, 2),
                'elapsed_reduction_at_least_50pct':2*new_ms<=old_ms}
    previous, current = old['token_usage'], result['token_usage']
    role_scope = lambda usage: sorted(role.split(':')[0] for role in usage['role_coverage'])
    if (previous['status'] == current['status'] == 'observed_role_windows'
            and role_scope(previous) == role_scope(current) and previous['observed_total_tokens']):
        old_tokens, new_tokens = previous['observed_total_tokens'], current['observed_total_tokens']
        compared['matched_role_windows_token_comparison'] = {
            'role_scope':role_scope(current), 'baseline_tokens':old_tokens, 'current_tokens':new_tokens,
            'reduction_pct':round(100*(old_tokens-new_tokens)/old_tokens, 2),
            'reduction_at_least_50pct':2*new_tokens<=old_tokens}
    return compared


def signed_comparison_scope(row, observation, views):
    if not views:
        return None, 'final_review_coverage_unverified'
    finished = comparison_scope(observation.get('comparison_scope'))
    if not finished:
        return None, 'workload_comparison_scope_unconfirmed'
    intake = row['intake_comparison'] if 'intake_comparison' in row.keys() else None
    if intake and json.loads(intake) != finished:
        return None, 'workload_changed_since_intake'
    return {**finished, 'required_view_count':len(views),
            'reviewed_view_count':len(set(observation['reviewed_views']))}, 'confirmed_at_signoff'


def frozen_json_evidence(evidence):
    for item in evidence:
        path = Path(item['path'])
        try:
            if path.suffix.casefold() != '.json' or path.stat().st_size > 1024 * 1024:
                continue
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != item['sha256']:
                continue
            receipt = json.loads(raw)
            if isinstance(receipt,dict):
                yield item, receipt
        except (OSError, ValueError):
            continue


def external_models_from_receipts(receipts, result_sha):
    models = set()
    for _,receipt in receipts:
        model = receipt.get('model')
        reviewed = (receipt.get('status') == 'pass' and receipt.get('dwg_sha256') == result_sha
                    and receipt.get('session_id') and receipt.get('author_session_id')
                    and receipt['session_id'] != receipt['author_session_id'])
        executed = (receipt.get('status') == 'ready_for_independent_review' and receipt.get('sha256') == result_sha
                    and receipt.get('sessionId') and receipt.get('attempt'))
        if (reviewed or executed) and isinstance(model,str) and model.startswith('gemini-'):
            models.add(('google',model))
    return models


def effective_signoff_time(marker, result_sha, receipts, accepted, published):
    def valid_time(value):
        try:
            stamp = datetime.fromisoformat(value)
            if stamp.tzinfo and accepted <= stamp <= published:
                return stamp.astimezone(timezone.utc)
        except (TypeError, ValueError):
            pass
        return None

    observed = {}
    for item,receipt in receipts:
        version = receipt.get('result_sha256') or receipt.get('dwg_sha256') or receipt.get('sha256')
        passed = receipt.get('status') == 'pass' or (receipt.get('result_scope') in ('batch','final')
                                                     and receipt.get('verdict') == 'pass')
        if version == result_sha and passed:
            stamp = valid_time(receipt.get('review_signed_at') or receipt.get('signed_at'))
            if stamp:
                observed.setdefault(stamp,item)
    if len(observed) == 1:
        stamp,item = next(iter(observed.items()))
        return stamp,SIGNED_TIME,{'source':'frozen_same_version_pass_receipt',**item}
    if len(observed) > 1:
        return published,PUBLISHED_TIME,{'source':'conflicting_same_version_pass_times'}
    stamp = valid_time(marker.get('review_signed_at'))
    if stamp:
        return stamp,SIGNED_TIME,{'source':'verified_original_batch_review_marker'}
    return published,PUBLISHED_TIME,{'source':'no_verifiable_review_signoff_time'}


def signoff(path, node, marker, result_sha, review_sha, *, publish=False, observation=None, evidence=(),
            cursor=native_cursor, now=utc_now, activity=None):
    """Read immutable metrics, or freeze them once from the original reviewer entry."""
    batch = marker.get('revision_batch_id')
    request = marker.get('request_id')
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path.as_uri()+'?mode='+('rw' if publish else 'ro'), uri=True, timeout=2)) as db, db:
        db.row_factory = sqlite3.Row
        if publish and activity is not None:
            db.execute('BEGIN IMMEDIATE')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='revision_measurement'").fetchone():
            return None
        linked = linked_review_batches(db,node,result_sha)
        if batch:
            if linked and all(item['batch_id'] != batch for item in linked):
                return None
            rows = db.execute('SELECT * FROM revision_measurement WHERE node=? AND batch_id=?', (node,batch)).fetchall()
        elif linked:
            rows = linked
        elif request and marker.get('input_version'):
            rows = db.execute('SELECT * FROM revision_measurement WHERE node=? AND request_id=? AND input_sha256=?',
                              (node,request,marker['input_version'])).fetchall()
        else:
            rows = []
        if len(rows) != 1:
            return None
        row = rows[0]
        if activity is not None and (not publish or not execution_matches(db,row,result_sha,activity['reviewer'])):
            return None
        if row['result']:
            if (row['result_sha256'],row['review_sha256']) == (result_sha,review_sha):
                return json.loads(row['result'])
            return None
        if not publish:
            return None
        begin_time = datetime.fromisoformat(row['accepted'])
        published = datetime.fromisoformat(now())
        receipts = list(frozen_json_evidence(evidence))
        signed_time,timing_basis,time_source = effective_signoff_time(marker,result_sha,receipts,begin_time,published)
        signed = signed_time.isoformat()
        elapsed = (signed_time-begin_time).total_seconds()
        if elapsed < 0:
            return None
        verified_views = observation if observation and observation.get('status') == 'recorded' else {}
        required, actual = verified_views.get('required_final_views'), verified_views.get('reviewed_views')
        views = sorted(set(required)) if required and actual and set(required) <= set(actual) else None
        profile, profile_status = signed_comparison_scope(row,verified_views,views)
        external = marker.get('external_models', [])
        if not isinstance(external,list) or not all(isinstance(x,list) and len(x)==2 and all(
                isinstance(v,str) and v for v in x) for x in external):
            external = [['unknown','unknown']]
        models = {tuple(item) for item in external} | external_models_from_receipts(receipts,result_sha)
        delegates = marker.get('delegated_threads', [])
        if not isinstance(delegates,list) or not all(isinstance(thread,str) and thread for thread in delegates):
            delegates = []
        db.execute('CREATE TABLE IF NOT EXISTS revision_delegate (thread TEXT PRIMARY KEY,batch_id TEXT NOT NULL)')
        result = {'status':'independently_signed', 'metric':METRIC, 'batch_id':row['batch_id'],
                  'acceptance':row['acceptance'],
                  'accepted_utc':row['accepted'], 'signed_utc':signed, 'total_wall_ms':round(1000*elapsed),
                  'published_utc':published.isoformat(), 'timing_basis':timing_basis, 'review_time_evidence':time_source,
                  'input_sha256':row['input_sha256'], 'result_sha256':result_sha, 'reviewed_views':views,
                  'comparison_scope':profile, 'comparison_scope_status':profile_status,
                  'comparison_scope_key':identity(profile) if profile else None,
                  'token_usage':measure_tokens(db,row,signed,cursor,sorted(models),sorted(set(delegates)))}
        result['comparison'] = compare(db,row,result,marker.get('comparison_batch_id'))
        result['comparison']['token_comparison_status'] = 'whole_project_token_coverage_unverified'
        if activity is not None:
            result.update(measure_activity(db,row,activity))
            if timing_basis != SIGNED_TIME:
                result.update(signed_utc=None,total_wall_ms=None,publication_proxy_wall_ms=round(1000*elapsed))
                result['token_usage'].update(status='partial_or_unknown',
                                             scope='accepted_to_review_publication_proxy')
        elif row['batch_id'].startswith('ytx-revision-'):
            observed = frozen_plot_activity(receipts,result_sha,begin_time,signed_time)
            if observed:
                shared_execution_schema(db)
                result.update(summarize_activity(db,row['batch_id'],(),observed))
        db.execute('''UPDATE revision_measurement SET signed=?,result_sha256=?,review_sha256=?,result=?
                      WHERE batch_id=? AND result IS NULL''', (signed,result_sha,review_sha,json_key(result),row['batch_id']))
        saved = db.execute('SELECT result,result_sha256,review_sha256 FROM revision_measurement WHERE batch_id=?',
                           (row['batch_id'],)).fetchone()
        return json.loads(saved['result']) if (saved['result_sha256'],saved['review_sha256']) == (result_sha,review_sha) else None


def google_usage(response):
    """Keep the official total. Missing breakdown fields stay unknown."""
    data = response['usageMetadata']
    prompt = data['promptTokenCount']
    total = data['totalTokenCount']
    tool = data.get('toolUsePromptTokenCount')
    candidates = data.get('candidatesTokenCount')
    thoughts = data.get('thoughtsTokenCount')
    cached = data.get('cachedContentTokenCount')
    if not all(type(v) is int and v >= 0 for v in (prompt,total)) or any(
            type(v) is not int or v < 0 for v in (tool,candidates,thoughts,cached) if v is not None):
        raise ValueError('Google 官方用量不是有效的非负整数')
    if prompt + sum(v for v in (tool,candidates,thoughts) if v is not None) > total or (cached is not None and cached > prompt):
        raise ValueError('Google 官方用量分项与总量冲突')
    if tool is not None and candidates is not None and thoughts is not None and prompt+tool+candidates+thoughts != total:
        raise ValueError('Google 官方用量分项与总量冲突')
    output = total-prompt-tool if tool is not None else candidates+thoughts if candidates is not None and thoughts is not None else None
    inputs = total-output if output is not None else None
    return {'input_tokens':inputs,'cached_input_tokens':cached,'output_tokens':output,
            'reasoning_output_tokens':thoughts,'total_tokens':total}


def record_google_usage(path, batch_id, receipt_path, actor, manager):
    raw = receipt_path.read_bytes()
    receipt = json.loads(raw)
    response = receipt['response']
    response_id, model = response['responseId'], response['modelVersion']
    if (receipt['batch_id'] != batch_id or not receipt.get('session_id') or not response_id
            or not isinstance(model,str) or not model.removeprefix('models/').startswith('gemini-')):
        raise ValueError('Google 回执缺原批、真实会话、实际模型或响应 ID')
    usage = google_usage(response)
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
        db.row_factory = sqlite3.Row
        batch = db.execute('SELECT * FROM revision_measurement WHERE batch_id=?', (batch_id,)).fetchone()
        if not batch or actor not in (manager,batch['executor'],batch['reviewer']):
            raise ValueError('此用量只能由原批登记角色补记')
        stamp = datetime.fromisoformat(receipt['response_utc'])
        if (not batch['signed'] or batch['result_sha256'] != receipt['result_sha256'] or stamp.tzinfo is None
                or not datetime.fromisoformat(batch['accepted']) <= stamp <= datetime.fromisoformat(batch['signed'])):
            raise ValueError('Google 响应时间或正式保存版不属于这次已签结返修')
        db.execute('''CREATE TABLE IF NOT EXISTS revision_google_usage (
            response_id TEXT PRIMARY KEY, batch_id TEXT NOT NULL, model TEXT NOT NULL,
            session_id TEXT NOT NULL, response_utc TEXT NOT NULL, usage TEXT NOT NULL,
            source TEXT NOT NULL, source_sha256 TEXT NOT NULL)''')
        prior = db.execute('SELECT * FROM revision_google_usage WHERE response_id=?', (response_id,)).fetchone()
        model = model.removeprefix('models/')
        stamp = stamp.astimezone(timezone.utc).isoformat()
        if prior:
            if (prior['batch_id'],prior['model'],prior['session_id'],prior['response_utc']) != (batch_id,model,receipt['session_id'],stamp):
                raise ValueError('此 Google 响应 ID 已绑定其他批次、模型或会话')
            previous = json.loads(prior['usage'])
            for key,value in previous.items():
                if value is not None and usage[key] is not None and value != usage[key]:
                    raise ValueError('同一 Google 响应 ID 的官方用量冲突')
                if usage[key] is None:
                    usage[key] = value
            if usage == previous:
                return
        db.execute('''INSERT INTO revision_google_usage VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(response_id) DO UPDATE SET usage=excluded.usage, source=excluded.source,
            source_sha256=excluded.source_sha256''', (response_id,batch_id,model,receipt['session_id'],stamp,
                json_key(usage),str(receipt_path),hashlib.sha256(raw).hexdigest()))


def usage_view(path, batch_id):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='revision_measurement'").fetchone():
            return {'status':'no_signed_measurement','batch_id':batch_id}
        row = db.execute('SELECT result FROM revision_measurement WHERE batch_id=?', (batch_id,)).fetchone()
        if not row or not row['result']:
            return {'status':'no_signed_measurement','batch_id':batch_id}
        result = json.loads(row['result'])
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='revision_google_usage'").fetchone():
            return result
        native = result['token_usage']
        rows = db.execute('SELECT * FROM revision_google_usage WHERE batch_id=? ORDER BY response_id', (batch_id,)).fetchall()
        by_model = {}
        for response in rows:
            by_model.setdefault(response['model'],[]).append(json.loads(response['usage']))
        if not by_model:
            return result
        groups = []
        for model,usages in sorted(by_model.items()):
            totals = {key:sum(u[key] for u in usages) if all(u[key] is not None for u in usages) else None for key in FIELDS}
            groups.append({'provider':'google','model':model,'status':'observed_official_receipts',
                           'responses':len(usages),**totals})
        native.update(status='partial_or_unknown', official_google_usage=groups,
                      official_google_receipts=[{'response_id':row['response_id'],'path':row['source'],
                                                'source_sha256':row['source_sha256']} for row in rows],
                      provider_coverage='official_google_responses_observed_batch_completeness_unverified')
        return result


SHARED_BATCH_PREFIX = 'cad-revision-'
START_KINDS = ('necessary_execution', 'necessary_independent_reopen', 'confirmed_redundant', 'unknown')


def require_text(value, field):
    if not isinstance(value,str) or not value.strip():
        raise ValueError(f'返修计量缺少 {field}')
    return value.strip()


def require_sha(value, field):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError(f'返修计量的 {field} 须用实际保存版或回执的 SHA-256')
    return value


def aware_time(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError('原始业务时间需要时区')
    return stamp.astimezone(timezone.utc)


def revision_batch_id(*, request_id, scope_id, input_sha256, stream='main'):
    """Return the same ID for the original request, scope and saved starting version."""
    require_sha(input_sha256,'input_sha256')
    return SHARED_BATCH_PREFIX + identity([
        require_text(request_id,'request_id'),require_text(scope_id,'scope_id'),
        require_text(stream,'stream'),input_sha256])


def cad_start_id(pid, created_unix, *, host=None):
    """Normalize the native process creation identity across receipts from one host."""
    if (type(pid) is not int or pid <= 0 or type(created_unix) not in (int,float)
            or not math.isfinite(created_unix) or created_unix <= 0):
        raise ValueError('CAD 启动身份须提供实际 PID 和原生进程创建 Unix 秒')
    if host is None:
        host = os.environ.get('COMPUTERNAME')
    return f'{require_text(host,"host").casefold()}/{pid}/{round(1000*created_unix)}'


def accept_revision(db_path, *, request_id, scope_id, input_sha256, executor, reviewer, manager=None,
                    stream='main', scope=None, comparison_scope=None, accepted_at=None, cursor_at_intake=False,
                    cursor=native_cursor, now=utc_now):
    """Record an authenticated original intake. The project entry verifies the actor first."""
    packet = {'request_id':require_text(request_id,'request_id'), 'node':require_text(scope_id,'scope_id'),
              'workstream':require_text(stream,'stream'), 'input_version':require_sha(input_sha256,'input_sha256'),
              'target_thread_id':require_text(executor,'executor'), 'source_thread_id':manager,
              'issue':scope, 'comparison_scope':comparison_scope}
    if manager is not None:
        packet['source_thread_id'] = require_text(manager,'manager')
    captured = aware_time(now())
    accepted = aware_time(accepted_at) if accepted_at is not None else captured
    if accepted > captured:
        raise ValueError('接单时间不能晚于当前记录时间')

    def capture(thread):
        snapshot = cursor(thread)
        if snapshot and accepted < captured and not cursor_at_intake:
            return {**snapshot, 'late_capture':True}
        return snapshot

    return begin(Path(db_path).resolve(),packet,require_text(reviewer,'reviewer'),cursor=capture,
                 now=accepted.isoformat,batch_prefix=SHARED_BATCH_PREFIX)


def shared_execution_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS revision_execution_observation (
        batch_id TEXT NOT NULL, receipt_id TEXT NOT NULL, saved_sha256 TEXT NOT NULL, activity TEXT NOT NULL,
        PRIMARY KEY(batch_id,receipt_id))''')
    db.execute('''CREATE INDEX IF NOT EXISTS revision_execution_saved
                  ON revision_execution_observation(saved_sha256,batch_id)''')
    db.execute('''CREATE TABLE IF NOT EXISTS revision_activity_identity (
        stream TEXT NOT NULL, event_id TEXT NOT NULL, batch_id TEXT NOT NULL,
        PRIMARY KEY(stream,event_id))''')


def event_observations(rows, fields):
    if rows is None:
        return []
    if not isinstance(rows,(list,tuple)) or not all(isinstance(row,dict) for row in rows):
        raise ValueError('CAD 启动和纸面出图须逐事件提供原业务回执')
    events = [{field:require_text(row.get(field),field) for field in fields} for row in rows]
    return sorted(events,key=lambda event:tuple(event[field] for field in fields))


def activity_observations(cad_starts, printed_pages):
    starts = event_observations(cad_starts,('start_id','kind','evidence'))
    if any(row['kind'] not in START_KINDS for row in starts):
        raise ValueError('CAD 启动原因必须区分已证必要、独立重开、确证重复或未知')
    return {'cad_starts':starts, 'printed_pages':event_observations(printed_pages,('print_id','view','evidence'))}


def coverage_flags(coverage, fields):
    if coverage is None:
        return {}
    if not isinstance(coverage,dict) or any(key not in fields or type(value) is not bool for key,value in coverage.items()):
        raise ValueError('计量证据完整性只接受明确的布尔字段')
    return coverage


def record_execution(db_path, *, batch_id, saved_sha256, executor, receipt_id, cad_starts=None,
                     printed_pages=None, timing=None, coverage=None):
    """Bind one saved version. False coverage retains observed events as a lower bound."""
    path = Path(db_path).resolve()
    require_sha(saved_sha256,'saved_sha256')
    receipt_id = require_text(receipt_id,'receipt_id')
    activity = activity_observations(cad_starts,printed_pages)
    complete = coverage_flags(coverage,('cad_starts','printed_pages'))
    activity['reported'] = {'cad_starts':cad_starts is not None and complete.get('cad_starts',True),
                            'printed_pages':printed_pages is not None and complete.get('printed_pages',True)}
    if timing is not None:
        if not isinstance(timing,dict) or any(
                type(value) not in (int,float) or not math.isfinite(value) or value < 0
                for value in timing.values() if value is not None):
            raise ValueError('执行阶段耗时须为非负毫秒或未知')
        activity['phase_ms'] = timing
    value = json_key(activity)
    if not path.is_file():
        return {'status':'no_intake_binding','batch_id':batch_id}
    with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='revision_measurement'").fetchone():
            return {'status':'no_intake_binding','batch_id':batch_id}
        batch = db.execute('SELECT executor,signed FROM revision_measurement WHERE batch_id=?',(batch_id,)).fetchone()
        if not batch or not batch_id.startswith(SHARED_BATCH_PREFIX):
            return {'status':'no_intake_binding','batch_id':batch_id}
        if batch[0] != executor:
            return {'status':'executor_mismatch','batch_id':batch_id}
        shared_execution_schema(db)
        prior = db.execute('''SELECT saved_sha256,activity FROM revision_execution_observation
                              WHERE batch_id=? AND receipt_id=?''',(batch_id,receipt_id)).fetchone()
        if prior and prior != (saved_sha256,value):
            return {'status':'conflicting_execution_receipt','batch_id':batch_id,'receipt_id':receipt_id}
        if not prior:
            if batch[1]:
                return {'status':'already_signed','batch_id':batch_id}
            db.execute('INSERT INTO revision_execution_observation VALUES (?,?,?,?)',
                       (batch_id,receipt_id,saved_sha256,value))
            claim_occurrences(db,batch_id,activity)
    return {'status':'execution_recorded','batch_id':batch_id,'receipt_id':receipt_id,'saved_sha256':saved_sha256}


def claim_occurrences(db, batch_id, activity):
    for stream, key in (('cad_starts','start_id'),('printed_pages','print_id')):
        db.executemany('INSERT OR IGNORE INTO revision_activity_identity VALUES (?,?,?)',
                       ((stream,event[key],batch_id) for event in activity[stream]))


def execution_matches(db, row, result_sha, reviewer):
    if not row['batch_id'].startswith(SHARED_BATCH_PREFIX) or row['reviewer'] != reviewer:
        return False
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='revision_execution_observation'").fetchone() and
                db.execute('SELECT 1 FROM revision_execution_observation WHERE batch_id=? AND saved_sha256=?',
                           (row['batch_id'],result_sha)).fetchone())


def view_numbers(value):
    if value is None:
        return None
    if not isinstance(value,(list,tuple)):
        raise ValueError('图纸范围须逐项使用正式图号')
    return sorted({require_text(view,'view') for view in value})


def record_independent_pass(db_path, *, batch_id, saved_sha256, reviewer, review_sha256, signed_at=None,
                            required_views=None, reviewed_views=None, reused_views=None, cad_starts=None,
                            printed_pages=None, coverage=None, comparison_scope=None, comparison_batch_id=None,
                            external_models=None, delegated_threads=None, evidence=(), cursor=native_cursor, now=utc_now):
    """Freeze a same-version independent pass; coverage refers to the entire revision."""
    path = Path(db_path).resolve()
    require_sha(saved_sha256,'saved_sha256')
    require_sha(review_sha256,'review_sha256')
    activity = activity_observations(cad_starts,printed_pages)
    reviewer = require_text(reviewer,'reviewer')
    required, reviewed, reused = map(view_numbers,(required_views,reviewed_views,reused_views))
    if required and reviewed is not None and not set(required) <= set(reviewed):
        return {'status':'incomplete_final_review_coverage','batch_id':batch_id}
    if reviewed is not None and reused and not set(reused) <= set(reviewed):
        return {'status':'reused_views_outside_final_review','batch_id':batch_id}
    complete = coverage_flags(coverage,('cad_starts','printed_pages','reused_views'))
    if complete.get('reused_views') and (reused is None or reviewed is None):
        raise ValueError('确认完整复用须同时提供终审图号和复用清单，零复用传空清单')
    match = next((row for row in find_revisions(path,saved_sha256=saved_sha256)
                  if row['batch_id'] == batch_id and row['reviewer'] == reviewer),None)
    if not match:
        return {'status':'no_matching_independent_execution','batch_id':batch_id}
    activity.update(reviewer=reviewer, reused_views=reused, coverage=complete)
    marker = {'revision_batch_id':batch_id,'review_signed_at':signed_at,
              'comparison_batch_id':comparison_batch_id, 'external_models':external_models or [],
              'delegated_threads':delegated_threads or []}
    observation = {'status':'recorded','required_final_views':required,'reviewed_views':reviewed,
                   'comparison_scope':comparison_scope}
    result = signoff(path,match['scope_id'],marker,saved_sha256,review_sha256, publish=True,
                     observation=observation,evidence=evidence,cursor=cursor,now=now,activity=activity)
    return result or {'status':'already_signed_other_review','batch_id':batch_id}


def batch_occurrences(db, batch_id, observations, stream, key, detail):
    events, conflicts = {}, set()
    for activity in observations:
        for event in activity[stream]:
            event_id = event[key]
            owner = db.execute('SELECT batch_id FROM revision_activity_identity WHERE stream=? AND event_id=?',
                               (stream,event_id)).fetchone()
            if owner[0] != batch_id:
                conflicts.add(event_id)
                continue
            previous = events.get(event_id)
            if not previous or (detail == 'kind' and previous[detail] == 'unknown' and event_id not in conflicts):
                events[event_id] = event
            elif previous[detail] != event[detail] and not (detail == 'kind' and event[detail] == 'unknown'):
                conflicts.add(event_id)
                events[event_id] = {**previous, detail:'unknown' if detail == 'kind' else None}
    return list(events.values()), sorted(conflicts)


def measure_activity(db, row, final):
    recorded = db.execute('''SELECT receipt_id,activity FROM revision_execution_observation
                             WHERE batch_id=? ORDER BY receipt_id''',(row['batch_id'],)).fetchall()
    return summarize_activity(db,row['batch_id'],[(item['receipt_id'],json.loads(item['activity'])) for item in recorded],final)


def summarize_activity(db, batch_id, recorded, final):
    observations = [event for _,event in recorded]
    claim_occurrences(db,batch_id,final)
    starts, start_conflicts = batch_occurrences(db,batch_id,[*observations,final],'cad_starts','start_id','kind')
    pages, page_conflicts = batch_occurrences(db,batch_id,[*observations,final],'printed_pages','print_id','view')
    coverage = final['coverage']
    missing_starts = [receipt for receipt,event in recorded if not event.get('reported',{}).get('cad_starts')]
    missing_pages = [receipt for receipt,event in recorded if not event.get('reported',{}).get('printed_pages')]
    starts_complete = bool(coverage.get('cad_starts')) and not start_conflicts and not missing_starts
    pages_complete = bool(coverage.get('printed_pages')) and not page_conflicts and not missing_pages
    reused_complete = bool(coverage.get('reused_views'))
    views = sorted({event['view'] for event in pages if event['view'] is not None})
    reused = final['reused_views']
    kinds = {kind:sum(event['kind']==kind for event in starts) for kind in START_KINDS}
    return {
        'cad_starts':{'status':'complete' if starts_complete else 'observed_partial' if starts else 'unknown',
                      'total':len(starts) if starts_complete else None, 'observed_total':len(starts) if starts else None,
                      'by_kind':kinds if starts_complete else None, 'observed_by_kind':kinds if starts else None,
                      'classification_complete':starts_complete and not kinds['unknown'],
                      'evidence':starts,'conflicted_event_ids':start_conflicts,'unobserved_receipts':missing_starts},
        'reprints':{'status':'complete' if pages_complete else 'observed_partial' if pages else 'unknown',
                    'paper_page_times':len(pages) if pages_complete else None,
                    'distinct_view_count':len(views) if pages_complete else None,
                    'observed_paper_page_times':len(pages) if pages else None,
                    'observed_views':views,'evidence':pages,'conflicted_event_ids':page_conflicts,
                    'unobserved_receipts':missing_pages,
                    'reused_final_view_count':len(reused) if reused_complete else None,
                    'observed_reused_final_views':reused},
        'execution_phase_ms_by_receipt':{receipt:event['phase_ms'] for receipt,event in recorded if 'phase_ms' in event},
    }


def local_plot_pdf(page):
    raw = page.get('output') or page.get('file') or page.get('pdf')
    if not isinstance(raw,str):
        return None
    path = Path(raw)
    try:
        if (not path.is_absolute() or path.suffix.casefold() != '.pdf'
                or ('bytes' in page and path.stat().st_size != page['bytes'])):
            return None
        with path.open('rb') as stream:
            if stream.read(5) == b'%PDF-':
                return path.resolve()
    except OSError:
        pass
    return None


def local_plot_json(path):
    try:
        if path.is_absolute() and path.stat().st_size <= 1024 * 1024:
            data = json.loads(path.read_bytes())
            if isinstance(data,dict):
                return data
    except (OSError,ValueError):
        pass
    return {}


def native_plot_rows(report):
    status = report.get('status')
    if status == 'PLOTTED':
        rows = report.get('completed')
    elif isinstance(status,str) and re.fullmatch(r'PLOTTED_\d+',status):
        rows = report.get('pages')
    else:
        rows = None
    return [row for row in rows if isinstance(row,dict)] if isinstance(rows,list) else []


def legacy_plot_launch(proof):
    """Read the launch bound to an original plot directory, including Windows FILETIME."""
    path = proof.parent / 'launch.json'
    launch = local_plot_json(path)
    job = launch.get('job')
    if not isinstance(job,str) or Path(job).resolve() != proof.parent:
        return None,None
    created = launch.get('created_unix',launch.get('created'))
    if type(created) is int and created >= 116444736000000000:
        created = (created - 116444736000000000) / 10_000_000
    try:
        key = cad_start_id(launch.get('pid'),created)
        stamp = datetime.fromtimestamp(created,timezone.utc)
        return {'start_id':key,'kind':'unknown','evidence':str(path)},stamp
    except (OSError,OverflowError,ValueError):
        return None,None


def frozen_plot_activity(receipts, result_sha, accepted, signed):
    """Recover physical observations already carried by the original project sign-off."""
    starts, prints, reuse_sets = [], [], set()
    known_pages, launches = {}, {}
    for _,report in receipts:
        if (report.get('schema') != 'named-a3-delivery/1' or report.get('state') != 'READY_FOR_REVIEW'
                or report.get('saved_sha256') != result_sha):
            continue
        events = report.get('revision_events')
        if not isinstance(events,dict):
            continue
        try:
            activity = activity_observations(events.get('cad_starts'),events.get('printed_pages'))
            coverage = coverage_flags(events.get('coverage'),('cad_starts','printed_pages','reused_views'))
            reused = view_numbers(events.get('reused_views'))
        except ValueError:
            continue
        starts.extend(activity['cad_starts'])
        prints.extend(activity['printed_pages'])
        by_view = {event['view']:event['print_id'] for event in activity['printed_pages']}
        rows = report.get('pages')
        for row in rows if isinstance(rows,list) else ():
            if not isinstance(row,dict):
                continue
            pdf = local_plot_pdf(row)
            if pdf and row.get('action') == 'printed' and row.get('code') in by_view:
                known_pages[pdf] = by_view[row['code']]
        if reused or coverage.get('reused_views') and reused == []:
            reuse_sets.add((frozenset(reused),bool(coverage.get('reused_views'))))

    for item,report in receipts:
        if report.get('sha256') != result_sha:
            continue
        combined = report.get('status') == 'COMBINED_WITH_NAMED_VIEW_DEPENDENCY_PROOF'
        rows = report.get('pages') if combined else native_plot_rows(report)
        if not isinstance(rows,list):
            continue
        try:
            explicit = set(view_numbers(report.get('actually_reprinted')) or []) if combined else set()
            reused = set(view_numbers(report.get('reused')) or []) if combined else set()
        except ValueError:
            continue
        names, valid = set(), set()
        for row in rows:
            if not isinstance(row,dict):
                continue
            code = row.get('code')
            pdf = local_plot_pdf(row)
            if not isinstance(code,str) or not code or not pdf:
                continue
            names.add(code)
            if combined and code in reused and code not in explicit:
                valid.add(code)
                continue
            if combined and (code not in explicit or row.get('physical_plot_sha256') != result_sha):
                continue
            evidence = Path(item['path']).resolve()
            pointer = row.get('proof_source')
            if combined and (not isinstance(pointer,str) or not Path(pointer).is_absolute()):
                continue
            proof = Path(pointer).resolve() if combined else evidence
            same_directory = pdf.is_relative_to(proof.parent)
            if combined and not same_directory:
                continue
            if combined:
                original = local_plot_json(proof)
                if original.get('sha256') != result_sha or not any(
                        page.get('code') == code and local_plot_pdf(page) == pdf for page in native_plot_rows(original)):
                    continue
            if proof not in launches:
                launches[proof] = legacy_plot_launch(proof) if same_directory else (None,None)
            launch,stamp = launches[proof]
            if stamp is not None and not accepted <= stamp <= signed:
                continue
            if launch:
                starts.append(launch)
            key = known_pages.get(pdf) or 'legacy-page:' + identity([str(pdf),result_sha,code])
            prints.append({'print_id':key,'view':code,'evidence':str(evidence)})
            valid.add(code)
        if combined:
            complete = bool(names) and names == valid == reused | explicit and not reused & explicit
            reuse_sets.add((frozenset(reused & valid),complete))
    if not starts and not prints and not reuse_sets:
        return None
    reused = sorted({view for views,_ in reuse_sets for view in views})
    return {'cad_starts':starts,'printed_pages':prints,'reused_views':reused if reuse_sets else None,
            'coverage':{'reused_views':len(reuse_sets)==1 and next(iter(reuse_sets))[1]}}


def find_revisions(db_path, *, scope_id=None, saved_sha256=None, pending=False):
    """Read matching shared batches, preserving ambiguity for the original project to resolve."""
    path = Path(db_path).resolve()
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        tables = {item[0] for item in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        has_execution = 'revision_execution_observation' in tables
        if 'revision_measurement' not in tables or (saved_sha256 and not has_execution):
            return []
        clauses = ["batch_id GLOB 'cad-revision-*'"]
        args = []
        if scope_id is not None:
            clauses.append('node=?')
            args.append(scope_id)
        if saved_sha256 is not None:
            clauses.append('batch_id IN (SELECT batch_id FROM revision_execution_observation WHERE saved_sha256=?)')
            args.append(saved_sha256)
        if pending:
            clauses.append('signed IS NULL')
        results = db.execute('''SELECT batch_id,request_id,node AS scope_id,stream,input_sha256,
            accepted AS accepted_utc, signed AS signed_utc,result_sha256,executor,reviewer,manager,result
            FROM revision_measurement WHERE '''+' AND '.join(clauses)+' ORDER BY accepted,batch_id',args).fetchall()
        found = []
        for record in results:
            row = dict(record)
            result = row.pop('result')
            if result:
                row['signed_utc'] = json.loads(result)['signed_utc']
            row['executions'] = [dict(event) for event in db.execute('''SELECT receipt_id,saved_sha256
                FROM revision_execution_observation WHERE batch_id=? ORDER BY receipt_id''',(row['batch_id'],))] if has_execution else []
            found.append(row)
        return found


def trial_report(db_path, batch_ids, *, now=utc_now, cursor=native_cursor):
    """Read accepted runs without touching their stored state. Compare like-for-like signed work only."""
    if not isinstance(batch_ids,(list,tuple)) or not batch_ids or len(batch_ids)!=len(set(batch_ids)):
        raise ValueError("比较须给出不同的原批次号")
    path=Path(db_path).resolve(strict=True)
    observed_at=now()
    rows=[]
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.row_factory=sqlite3.Row
        db.execute("BEGIN")
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for key in batch_ids:
            rec=db.execute("SELECT * FROM revision_measurement WHERE batch_id=?",(key,)).fetchone()
            if rec is None:
                raise ValueError("找不到原收件记录："+key)
            started=aware_time(rec["accepted"])
            result=json.loads(rec["result"]) if rec["result"] else {}
            finished=(result.get("status")=="independently_signed" and result.get("timing_basis")==SIGNED_TIME
                      and result.get("signed_utc") and result.get("result_sha256")==rec["result_sha256"]
                      and rec["review_sha256"] and rec["executor"]!=rec["reviewer"])
            actual=result.get("token_usage",{})
            if not result:
                # No delegates are claimed from this read-only progress view.
                actual=measure_tokens(db,rec,observed_at,cursor,[],[])
                actual["status"]="live_partial"

            phases = {}
            attempts=0
            if "revision_execution_observation" in tables:
                for event in db.execute("SELECT receipt_id,activity FROM revision_execution_observation WHERE batch_id=?",(key,)):
                    attempts+=1
                    parts=json.loads(event["activity"]).get("phase_ms")
                    if parts:phases[event["receipt_id"]]=parts
            if "revision_review_version" in tables:
                n=int(db.execute("SELECT COUNT(DISTINCT version) FROM revision_review_version WHERE batch_id=?",(key,)).fetchone()[0])
            else:
                n=0
            scope=result.get("comparison_scope_key")
            if not result and rec["intake_comparison"]:
                scope=identity(json.loads(rec["intake_comparison"]))

            effort=[v for v in actual.get("by_role_model_effort",[]) if v["role"]=="executor"]
            issues=[]
            if not finished:issues.append("await_verified_independent_pass")
            if not scope:issues.append("comparison_scope_missing")
            if len(effort)!=1 or any(not v.get("effort") or v.get("provider")=="unknown" for v in effort):
                issues.append("executor_effort_unknown_or_mixed")
            if actual.get("status")!="observed_role_windows" or actual.get("observed_total_tokens") is None:
                issues.append("usage_incomplete")
            if result.get("total_wall_ms") is None:issues.append("signed_time_unavailable")
            rows.append({"batch_id":key,"scope_id":rec["node"],"stream":rec["stream"],"intake":rec["acceptance"],
                         "source":rec["input_sha256"],"scope_key":scope,"reviewer":rec["reviewer"],
                         "original_scope":rec["scope"],
                         "review_sha256":rec["review_sha256"],"signed":bool(finished),
                         "wall_ms":result.get("total_wall_ms") if finished else None,
                         "elapsed_ms":None if result else max(0,round((aware_time(observed_at)-started).total_seconds()*1000)),
                         "execution_receipts":attempts,"versions_sent_to_review":n,
                         "execution_phase_ms":phases, "reprints":result.get("reprints"),
                         "cad_starts":result.get("cad_starts"),"reviewed_views":result.get("reviewed_views"),
                         "model_usage":actual.get("by_role_model_effort",[]),"token_coverage":actual.get("status"),
                         "role_coverage":actual.get("role_coverage",{}),
                         "tokens":actual.get("observed_total_tokens"),"ineligible":issues})
    profiles={(r["source"],r["scope_id"],r["stream"],r["intake"],r["scope_key"],r["original_scope"],r["reviewer"]) for r in rows}
    qualified=len(rows)>1 and len(profiles)==1 and not any(r["ineligible"] for r in rows)
    return {"status":"same_task_signed" if qualified else "observations_only",
            "price_comparison":"requires_actual_billing_receipts","automatic_model_change":False,
            "same_scope":len(rows)>1 and len(profiles)==1 and bool(rows[0]["scope_key"]),
            "fastest":min(rows,key=lambda r:r["wall_ms"])["batch_id"] if qualified else None,
            "lowest_tokens":min(rows,key=lambda r:r["tokens"])["batch_id"] if qualified else None,"runs":rows}




if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description="只读原返修台账，查看在途用时与独审后分模型对照")
    parser.add_argument("--db",type=Path,required=True)
    parser.add_argument("--batch",nargs="+",required=True)
    args=parser.parse_args()
    try:
        print(json.dumps(trial_report(args.db,args.batch),ensure_ascii=False,indent=2))
    except (ValueError,KeyError,OSError,sqlite3.Error) as exc:
        parser.error(str(exc))
