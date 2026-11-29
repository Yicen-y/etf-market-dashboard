from scripts.overview_incremental import run_extras
from scripts.update_orchestration import run_supplemental
from scripts.jobs import claim_job, record_dataset_rows, get_job_detail


def test_extras_report_completed_flow_before_next_task(tmp_path):
    seen=[]
    job,_=claim_job(tmp_path,'progress-test','2026-11-23','test')
    def record(item):
        seen.append(item)
        record_dataset_rows(tmp_path,job['job_id'],[item])
    def strength(_):
        assert seen[0]['dataset_id']=='etf_shares_flow'
        assert get_job_detail(tmp_path,job['job_id'])['datasets'][0]['latest_date']=='2026-11-23'
        return 0
    rows=run_extras(tmp_path/'market.db','20261123',sw_codes=(),
        flow_update=lambda:{'providerStatus':[{'status':'success'}],'inserted':1,'latestTradeDate':'2026-11-23'},
        strength_refresh=strength,on_result=record)
    assert seen==rows


def test_supplemental_reports_before_next_provider(tmp_path):
    seen=[]
    def credential():
        assert seen and seen[0]['dataset_id']=='industry_total_return'
        return None
    rows=run_supplemental(tmp_path/'market.db','20261123',industry_sync=lambda **_:[],
                         credential_check=credential,on_result=seen.append)
    assert rows==seen
