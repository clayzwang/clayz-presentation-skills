"""Plan single-series period comparisons and layered native flow pages."""
from graphlib import TopologicalSorter
from math import isfinite
from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt
from pptx.dml.color import RGBColor
from .table_page import height, _text
from .series_and_edges import check_series, multi_chart, long_edge_plan, write_edge
from .native_details import metric_panel
from . import parametric_expressions


def read_series(chart):
    if len(chart.plots)!=1 or not len(chart.series):
        raise ValueError("select a single category plot")
    if chart.chart_type not in (XL_CHART_TYPE.COLUMN_CLUSTERED,XL_CHART_TYPE.LINE_MARKERS,XL_CHART_TYPE.BAR_CLUSTERED):
        raise ValueError("expected a clustered column or marked line plot")
    if len(chart.series)>1:
        result=dict(categories=[c.label for c in chart.plots[0].categories],
                    series_list=[dict(name=s.name,values=list(s.values)) for s in chart.series],
                    kind={XL_CHART_TYPE.COLUMN_CLUSTERED:"column",XL_CHART_TYPE.BAR_CLUSTERED:"bar",XL_CHART_TYPE.LINE_MARKERS:"line"}[chart.chart_type])
        check_series(result)
        return result
    if chart.chart_type==XL_CHART_TYPE.BAR_CLUSTERED:
        raise ValueError("single-series importer accepts column and line charts")
    data=chart.series[0]
    return dict(categories=[c.label for c in chart.plots[0].categories],
                series=data.name,values=list(data.values),
                kind="column" if chart.chart_type==XL_CHART_TYPE.COLUMN_CLUSTERED else "line")


def period_comparison(content):
    data=content['data'];cats,vals=data['categories'],data['values']
    if len(cats)!=len(vals) or len(vals)<2 or not all(isinstance(v,(int,float)) and isfinite(v) for v in vals):
        raise ValueError("provide at least two ordered numeric observations")
    if len(set(cats))!=len(cats):
        raise ValueError("duplicate periods")
    previous,latest=vals[-2:];delta=latest-previous
    if previous<=0:
        raise ValueError("relative comparison requires a positive comparison base")
    move="上升" if delta>0 else "下降" if delta<0 else "持平"
    change=move+f"{abs(delta/previous):.1%}" if delta else move
    def label(period):
        suffix=content.get('period_suffix','')
        return period[:4]+suffix+period[4:] if suffix and period[:4].isdigit() else period
    return (f"{label(cats[-1])}{content['measure']}较上期{change}",
            f"{label(cats[-2])}为 {previous:,.2f} {content['unit']}，{label(cats[-1])}为 {latest:,.2f} {content['unit']}。")


def plan(content, style):
    width=style['width']-2*style['margin'];margin=style['margin'];font=style['font']
    if content['type']=='chart':
        if 'series_list' in content['data']:
            check_series(content['data'])
            title=content['title']
            conclusion=content['data']['categories'][-1]+'：'+'，'.join(
                s['name']+' '+format(s['values'][-1],content.get('summary_format',',.2f'))+' '+content['unit']
                for s in content['data']['series_list'])+'。'
        else:
            title,conclusion=period_comparison(content)
    elif content['type'] in ('flow', 'expression'):
        title,conclusion=content['title'],content['conclusion']
    else:
        raise ValueError("unknown page type")
    title_h=height(title,width,style['title_pt'],font)+10
    body_top=style['top']+title_h+35
    result=dict(title=title,conclusion=conclusion,title_box=[margin,style['top'],width,title_h],
                caption_box=[margin,body_top-28,width,24])
    ch=height(conclusion,width-12,style['summary_pt'],font)+14
    if content['type']=='chart':
        n=len(content['data']['categories'])
        if width/n<46:
            raise ValueError("too many visible periods for this chart width")
        result['chart_box']=[margin,body_top,width,style['chart_height']]
        bottom=body_top+style['chart_height']
    elif content['type']=='flow':
        nodes=content['nodes'];edges=content['edges']
        ids=[n['id'] for n in nodes];parents={i:[] for i in ids}
        if not ids or len(set(ids))!=len(ids):
            raise ValueError("unique node ids required")
        for e in edges:
            a,b=e['start'],e['end']
            if a not in parents or b not in parents or a in parents[b]:
                raise ValueError("unknown or duplicate edge")
            parents[b].append(a)
        depth={}
        for k in TopologicalSorter(parents).static_order():
            depth[k]=max((depth[parent]+1 for parent in parents[k]),default=0)

        levels=max(depth.values())+1;gap=style['col_gap'];row_gap=style['row_gap']
        cw=(width-(levels-1)*gap)/levels
        if cw<style['min_node_width']:raise ValueError("too many layers for the available width")
        boxes={};level_heights=[]
        for level in range(levels):
            y=0
            for n in nodes:
                if depth[n['id']]!=level:continue
                nh=max(style['min_node_height'],height(n['text'],cw-22,style['node_pt'],font)+22)
                boxes[n['id']]=[margin+level*(cw+gap),y,cw,nh];y+=nh+row_gap
            level_heights.append(y-row_gap)
        max_h=max(level_heights)
        for k,box in boxes.items():box[1]+=body_top+(max_h-level_heights[depth[k]])/2
        # Give the source of a long edge its own lane below intervening layers.
        lane_sources=list(dict.fromkeys(e['start'] for e in edges if depth[e['end']]>depth[e['start']]+1))
        bottom=body_top+max_h
        for k in lane_sources:
            boxes[k][1]=bottom+row_gap
            bottom=boxes[k][1]+boxes[k][3]
        result['long_edges']=long_edge_plan(boxes,edges,depth,(style['width'],style['height']))
        result['nodes']=boxes
    else:
        bottom = style['footer_y'] - ch - 34
        if bottom <= body_top:
            raise ValueError('No body space is left for the expression regions')
        result['expressions'] = parametric_expressions.measure(
            content['expressions'], [margin, body_top, width, bottom-body_top], style)
    result['summary_box']=[margin,bottom+22,width,ch]
    if bottom+22+ch+12>style['footer_y']:raise ValueError("content would overlap the source line")
    return result


def color(value):return RGBColor.from_string(value)


def text_box(slide,name,box,text,size,family,ink,bold=False,node=False):
    args=[Pt(v) for v in box]
    s=(slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,*args) if node else slide.shapes.add_textbox(*args))
    s.name=name;tf=s.text_frame
    tf.margin_left=tf.margin_right=Pt(10 if node else 2);tf.margin_top=tf.margin_bottom=Pt(3)
    tf.vertical_anchor=MSO_ANCHOR.MIDDLE
    _text(tf,text,size,family,bold,ink,PP_ALIGN.LEFT)
    if node:
        s.fill.solid();s.fill.fore_color.rgb=color('E4F0EE');s.line.color.rgb=color('8AB2AE');s.line.width=Pt(.8)
        for ref in s._element.xpath('./p:style/a:effectRef'):ref.set('idx','0')
    return s


def write(slide,c,style,layout):
    family=style['family'];width=style['width']-2*style['margin']
    objects = None
    text_box(slide,'标题',layout['title_box'],layout['title'],style['title_pt'],family,'173D41',True)
    text_box(slide,'口径',layout['caption_box'],c['caption'],13,family,'166C68',True)
    if c['type']=='chart':
        d=c['data']
        if 'series_list' in d:
            multi_chart(slide.shapes,[Pt(v) for v in layout['chart_box']],d,family,c.get('number_format','0.00'))
        else:
            chart=metric_panel(slide.shapes,[Pt(v) for v in layout['chart_box']],d['categories'],d['series'],d['values'],kind=d['kind'])
            chart.has_title=False;chart.has_legend=False;chart.font.name=family;chart.font.size=Pt(12)
            series=chart.series[0]
            if d['kind']=='column':
                series.format.fill.solid();series.format.fill.fore_color.rgb=color('167A75')
            else:series.format.line.color.rgb=color('167A75')
            labels=chart.plots[0].data_labels;labels.number_format='0.00'
            labels.position=XL_LABEL_POSITION.OUTSIDE_END if d['kind']=='column' else XL_LABEL_POSITION.ABOVE
            labels.font.size=Pt(12)
    elif c['type']=='flow':
        nodes={n['id']:text_box(slide,n['id'],layout['nodes'][n['id']],n['text'],style['node_pt'],family,'163B40',node=True) for n in c['nodes']}
        routes={spec['index']:spec for spec in layout.get('long_edges',[])}
        for i,e in enumerate(c['edges']):
            link=write_edge(slide,nodes,e,routes.get(i))
            link.line.color.rgb=color('297D78');link.line.width=Pt(1.6)
    else:
        objects = parametric_expressions.write(
            slide.shapes, c['expressions'], layout['expressions'], style)
    text_box(slide,'表述',layout['summary_box'],layout['conclusion'],style['summary_pt'],family,'183D41',True)
    text_box(slide,'来源',[style['margin'],style['footer_y'],width,25],c['source'],9,family,'50696D')
    return objects
