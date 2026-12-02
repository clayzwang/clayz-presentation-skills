"""Native multi-series comparison and single-object routing between graph layers."""
from math import ceil, floor, isfinite, log10
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION
from pptx.util import Pt
from .obstacle_routes import choose_route, write_routes
from .native_components import join_rectangles

PALETTE=('147A76','C46D35','525991','536C46','97617A')


def check_series(data):
    cats=data['categories']; series=data['series_list']
    if data['kind'] not in ('column','line','bar') or not cats or len(set(cats))!=len(cats):
        raise ValueError("expected distinct categories and a supported chart type")
    names=[s['name'] for s in series]
    if not 2<=len(series)<=len(PALETTE) or not all(names) or len(set(names))!=len(names):
        raise ValueError("expected two to five named, distinct series in a common unit")
    for s in series:
        if len(s['values'])!=len(cats) or not all(isinstance(v,(int,float)) and isfinite(v) for v in s['values']):
            raise ValueError("each series needs one numeric value for each category")


def multi_chart(shapes,box,data,family,fmt="0.00"):
    check_series(data)
    workbook=CategoryChartData(number_format=fmt);workbook.categories=data['categories']
    for series in data['series_list']:
        workbook.add_series(series['name'],series['values'],number_format=fmt)
    kind={'column':XL_CHART_TYPE.COLUMN_CLUSTERED,'bar':XL_CHART_TYPE.BAR_CLUSTERED,'line':XL_CHART_TYPE.LINE_MARKERS}[data['kind']]
    frame=shapes.add_chart(kind,*box,workbook)
    chart=frame.chart
    chart.has_legend=True;chart.legend.position=XL_LEGEND_POSITION.BOTTOM;chart.legend.include_in_layout=False
    chart.legend.font.name=family;chart.legend.font.size=Pt(9);chart.has_title=False;chart.font.name=family;chart.font.size=Pt(10)
    chart.category_axis.tick_labels.font.size=Pt(9)
    chart.value_axis.tick_labels.font.size=Pt(9)
    chart.plots[0].has_data_labels=False
    for s,hue in zip(chart.series,PALETTE):
        if data['kind'] in ('column','bar'):
            s.format.fill.solid();s.format.fill.fore_color.rgb=RGBColor.from_string(hue)
        else:
            s.format.line.color.rgb=RGBColor.from_string(hue)
    chart.category_axis.tick_label_position=XL_TICK_LABEL_POSITION.LOW
    plot=chart.plots[0];plot.has_data_labels=True
    labels=plot.data_labels;labels.show_value=True;labels.number_format=fmt
    labels.position=XL_LABEL_POSITION.OUTSIDE_END if data['kind']!='line' else XL_LABEL_POSITION.ABOVE
    labels.font.name=family;labels.font.size=Pt(9)
    if data['kind']=='bar':
        chart.category_axis.reverse_order=True
        values=[v for series in data['series_list'] for v in series['values']]
        span=max(max(values),0)-min(min(values),0) or 1
        magnitude=10**floor(log10(span/5))
        tick=next(x*magnitude for x in (1,2,5,10) if x*magnitude>=span/5)
        chart.value_axis.major_unit=tick
        chart.value_axis.minimum_scale=floor((min(min(values),0)-span*.13)/tick)*tick
        chart.value_axis.maximum_scale=ceil((max(max(values),0)+span*.13)/tick)*tick
    return frame


def long_edge_plan(boxes,edges,depth,extent,gutter=6):
    """Use actual node boxes. Reserve a lane before calling when levels overlap."""
    planned=[]
    for i,e in enumerate(edges):
        a,b=e['start'],e['end']
        if depth[b]<=depth[a]+1:continue
        def rect(k):
            x,y,w,h=boxes[k]
            return x,y,x+w,y+h
        obstacles=[(l-gutter,t-gutter,r+gutter,bt+gutter)
                   for k in boxes if k not in (a,b) for l,t,r,bt in (rect(k),)]
        path=choose_route(rect(a),rect(b),obstacles,extent,(3,1),gutter)
        if path is None:
            raise ValueError(f"no clear single-elbow lane for {a} to {b}")
        planned.append(dict(index=i,sites=path['sites'],points=path['points']))
    return planned


def write_edge(slide,nodes,e,spec=None):
    line=join_rectangles(slide.shapes,dict(start_object_id=e['start'],end_object_id=e['end'],
                        connector_id=e['start']+' → '+e['end']),nodes,start_side='right',end_side='left',arrow=e['arrow'])
    if spec:
        route_existing(slide,line,nodes,e,spec)
    return line


def route_existing(slide,line,nodes,e,spec):
    route=dict(id=line.shape_id,nodes=[nodes[e[k]].shape_id for k in ('start','end')],
               points=[[int(Pt(v)) for v in point] for point in spec['points']],sites=spec['sites'])
    write_routes(slide,dict(routes=[route]))
