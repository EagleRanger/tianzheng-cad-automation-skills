"""Replay the isolated 1-1 regression. Uses saved native products, never launches CAD."""
from pathlib import Path
import argparse, json, sys, copy, math
import generate_section as tool
import section_model as sm

def check_case(root):
    grid, host, terrain = tool.modules()
    from shapely.geometry import box, Polygon
    conf=sm.load(root/'断面作业.json')
    source=sm.load(conf['native_survey'])
    params=sm.load(root/'人工调整.json')
    variant=root/'接口隔离测试_不交付'
    case=sm.load(variant/'仅回归_合成数值.json')
    baseline=tool.verify(root/'正式入口终印',conf,params,terrain)
    extra=tool.verify(variant/'四项净距重验',conf,case,terrain)
    marks,original=sm.drawing(source,conf,params,terrain)
    edited,changed=sm.drawing(source,conf,case,terrain)
    assert original['existing']==changed['existing'] and original['section']==changed['section']
    assert original['extra']=={} and set(changed['extra'])=={'wall','toe','water'}
    assert all(math.isclose(a['value'],b,abs_tol=1.e-7)for a,b in zip(original['levels'],[346.79,347.56],strict=True))
    assert changed['levels'][0]['value']==346.89
    assert [round(x['current_mm'])for x in original['details']]==[4002,1882,14692,2978,4782,4000]
    def separation(tag):
        folder=variant/tag
        data=sm.load(folder/'reopen/native.json')
        db={q['h']:q for q in data['members']}
        active={i['id']:db[i['h']]for i in sm.load(folder/'build/write.json')['rows']}
        def ink(name):
            rows=active[name]['children']
            return [box(*q['b'])for q in rows]
        wall=Polygon([v[:2]for v in active['wall']['geometry']['verts']])
        ratio=data['section']['CustomScale']
        return {'wall_mm':ratio*min(wall.distance(x)for x in ink('wall-toe')),
                'water_slope_mm':ratio*min(x.distance(y)for x in ink('water-note')for y in ink('slope-toe'))}
    before=separation('四项终检')
    after=separation('四项净距重验')
    assert before['wall_mm']==0 and before['water_slope_mm']<.6 and min(after.values())>.6
    failures=[]
    for field,value in [('坡脚',dict(s=-.7,z=345.15)),('墙趾',dict(case['墙趾'],底宽_m=.1)),('水位',dict(case['水位'],范围=[4.,2.])),('附加坡折',[dict(s=2.6,z=344.)])]:
        try:sm.manual(dict(case,**{field:value}),changed['section'],source)
        except ValueError as err:failures.append(str(err))
    broken=copy.deepcopy(conf)
    broken['cut']['hits']['范围起'][1]+=1
    try:sm.cut_plan(source,broken)
    except ValueError as err:failures.append(str(err))
    assert len(failures)==5
    return dict(primary=baseline['sha256'],test_only=extra['sha256'],elements=[len(marks),len(edited)],old_clearances=before,new_clearances=after,rejections=failures)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run',type=Path)
    result=check_case(parser.parse_args().run)
    print(json.dumps(result,ensure_ascii=False))
