import math
from scripts.anchor.domain import indicators, standard_deviation_channel


def test_population_channel_and_gap_do_not_change_existing_metrics():
    days=['01','02','03','04','05','06','07','08']
    rows=indicators(days,{'01':1.,'02':2.,'03':3.,'05':4.,'06':5.,'07':6.,'08':7.},window=3)
    result=standard_deviation_channel(rows,3,2,1)
    sigma=math.sqrt(2/3)
    assert result[2]['std']==sigma
    assert result[2]['upper']==2+2*sigma
    assert result[2]['lower']==2-sigma
    assert result[4]['upper'] is None
    assert result[5]['upper'] is None
    assert result[6]['std']==sigma
    for old,new in zip(rows,result):
        for key in ('tradeDate','close','ma','deviation','rsi','quality'):
            assert old[key]==new[key]
    assert 'std' not in rows[2]
