
import os, sys, platform
import numpy as np
import pandas as pd
import streamlit as st
import pydeck as pdk
import plotly.graph_objects as go

st.set_page_config(page_title="CFIPS V3 GIS + Network", page_icon="🛡️", layout="wide")
st.title("🛡️ CCAP Fraud Intelligence & Prevention System — V3")
st.caption("GIS provider risk map + hotspot view + network fraud visualization + pre-payment controls.")

RED_DEFAULT = 0.85
AMBER_DEFAULT = 0.60

CONTROL = {
    "Red": ("HOLD PAYMENT", "Immediate priority audit; hold payment pending verification; site inspection within 10 days", 7),
    "Amber": ("REVIEW REQUIRED", "Desk review; document request; verify attendance; schedule inspection within 90 days", 30),
    "Green": ("AUTO APPROVE / ROUTINE MONITORING", "Routine monitoring; random audit pool; continue standard documentation controls", 0),
}

@st.cache_data
def load_data():
    if os.path.exists("sample_ccap_fraud_data_gis_network.csv"):
        return pd.read_csv("sample_ccap_fraud_data_gis_network.csv")
    return pd.DataFrame()

def ensure(df):
    d=df.copy()
    defaults = {
        "provider_id":"", "provider_name":"", "region":"Unknown", "provider_address":"",
        "city":"", "state":"MN", "zip_code":"", "shared_address_group":"",
        "shared_bank_group":"", "shared_staff_group":""
    }
    for c,v in defaults.items():
        if c not in d.columns: d[c]=v
    nums = ["lat","lon","licensed_capacity","enrolled_children","attendance_rate_true",
            "billed_attendance_rate","staff_count","violations_hist","claim_growth",
            "avg_claim_per_childday","dup_time_ratio","weekend_billing_ratio",
            "num_bank_accounts","shared_address_count","shared_bank_account_count",
            "shared_staff_count","parent_denial_count","locked_empty_visits_30d",
            "cross_program_flag","prior_ip_v_flag","current_license_status_risk",
            "risk_score_prev","payment_amount_current"]
    for c in nums:
        if c not in d.columns: d[c]=0
        d[c]=pd.to_numeric(d[c], errors="coerce")
    d["absent_billed_gap"]=(d["billed_attendance_rate"].fillna(0)-d["attendance_rate_true"].fillna(0)).clip(0,1)
    d["capacity_utilization"]=np.where(d["licensed_capacity"].fillna(0)>0, d["enrolled_children"].fillna(0)/d["licensed_capacity"].fillna(0), 0)
    d["capacity_overrun"]=(d["capacity_utilization"]-1).clip(0,.75)
    d["staff_child_ratio"]=np.where(d["enrolled_children"].fillna(0)>0, d["staff_count"].fillna(0)/d["enrolled_children"].fillna(0), 0)
    d["ratio_violation_score"]=((.10-d["staff_child_ratio"]).clip(0,.10)/.10)
    return d

def score(d, amber=.60, red=.85):
    d=d.copy()
    net = (
        .22*(d["shared_address_count"].clip(0,3)/3) +
        .26*(d["shared_bank_account_count"].clip(0,2)/2) +
        .14*(d["shared_staff_count"].clip(0,2)/2) +
        .12*((d["num_bank_accounts"].clip(1,4)-1)/3) +
        .14*d["cross_program_flag"].clip(0,1) +
        .12*d["prior_ip_v_flag"].clip(0,1)
    ).clip(0,1)
    base = (
        .18*d["absent_billed_gap"].clip(0,1) +
        .15*d["dup_time_ratio"].clip(0,1) +
        .12*d["weekend_billing_ratio"].clip(0,1) +
        .10*(d["violations_hist"].clip(0,5)/5) +
        .10*d["claim_growth"].clip(0,1) +
        .08*(d["capacity_overrun"].clip(0,.5)*2) +
        .06*d["ratio_violation_score"].clip(0,1) +
        .08*(d["parent_denial_count"].clip(0,3)/3) +
        .07*(d["locked_empty_visits_30d"].clip(0,2)/2) +
        .06*d["current_license_status_risk"].clip(0,1)
    )
    d["network_risk_score"]=net.round(3)
    d["risk_score"]=(.82*base+.18*net).clip(0,1.2).round(3)
    d["risk_band"]=np.where(d["risk_score"]>=red,"Red",np.where(d["risk_score"]>=amber,"Amber","Green"))
    d["risk_change"]=(d["risk_score"]-d["risk_score_prev"]).round(3)
    d["trend_flag"]=np.select([d["risk_change"]>=.20,d["risk_change"]>=.10,d["risk_change"]<=-.10],
                              ["Rapid risk increase","Moderate risk increase","Risk decreased"], "Stable")
    d["payment_decision"]=d["risk_band"].map(lambda x: CONTROL[x][0])
    d["recommended_action"]=d["risk_band"].map(lambda x: CONTROL[x][1])
    d["recommended_SLA_days"]=d["risk_band"].map(lambda x: CONTROL[x][2])
    d["payment_at_risk"]=np.where(d["risk_band"].eq("Red"),d["payment_amount_current"],0)
    d["network_flag"]=np.select([
        d["shared_bank_account_count"]>0, d["shared_address_count"]>0, d["shared_staff_count"]>0,
        d["cross_program_flag"]>0, d["prior_ip_v_flag"]>0],
        ["Shared bank account","Shared address","Shared staff","Cross-program flag","Prior IPV/fraud marker"],
        "No network flag")
    reasons=[]
    for _,r in d.iterrows():
        out=[]
        if r.absent_billed_gap>=.15: out.append("Large absent vs billed gap")
        if r.dup_time_ratio>=.10: out.append("Duplicate/overlapping time claims")
        if r.weekend_billing_ratio>=.15: out.append("High weekend/holiday billing")
        if r.violations_hist>=2: out.append("Prior violations")
        if r.capacity_overrun>.03: out.append("Capacity overrun")
        if r.claim_growth>.25: out.append("Rapid claim growth")
        if r.parent_denial_count>=1: out.append("Parent denial/complaint")
        if r.locked_empty_visits_30d>=1: out.append("Locked/empty visit")
        reasons.append("; ".join(out[:5]) if out else "No major rule trigger")
    d["top_reasons"]=reasons
    d["risk_color"]=d["risk_band"].map({"Red":[220,53,69,190],"Amber":[255,193,7,180],"Green":[40,167,69,170]})
    d["marker_radius"]=(300+d["risk_score"]*1400).round(0)
    return d

def risk_map(data, heat=False):
    m=data.dropna(subset=["lat","lon"]).copy()
    if m.empty:
        st.info("No lat/lon available. Add provider geocodes or ZIP centroids.")
        return
    view=pdk.ViewState(latitude=m.lat.mean(), longitude=m.lon.mean(), zoom=6, pitch=0)
    if heat:
        m["weight"]=m["risk_score"]
        layer=pdk.Layer("HeatmapLayer", data=m, get_position="[lon, lat]", get_weight="weight", radiusPixels=60)
    else:
        layer=pdk.Layer("ScatterplotLayer", data=m, get_position="[lon, lat]",
                        get_radius="marker_radius", get_fill_color="risk_color",
                        pickable=True, opacity=.75)
    tooltip={"html":"<b>{provider_name}</b><br/>{provider_id}<br/>Risk: {risk_score} ({risk_band})<br/>Decision: {payment_decision}<br/>{top_reasons}",
             "style":{"backgroundColor":"white","color":"black"}}
    st.pydeck_chart(pdk.Deck(map_style=None, initial_view_state=view, layers=[layer], tooltip=tooltip), use_container_width=True)

def network_fig(data, max_nodes=40):
    d=data.sort_values(["network_risk_score","risk_score"], ascending=False).head(max_nodes)
    nodes=[]; edges=[]
    for _,r in d.iterrows():
        pid=r.provider_id
        nodes.append((pid,pid,"provider",r.risk_score,r.risk_band))
        for col,prefix in [("shared_address_group","Address"),("shared_bank_group","Bank"),("shared_staff_group","Staff")]:
            val=str(r.get(col,"")).strip()
            if val:
                nid=f"{prefix}: {val}"
                nodes.append((nid,nid,"network",0,"Network")); edges.append((pid,nid))
    seen={x[0]:x for x in nodes}; nodes=list(seen.values())
    prov=[n for n in nodes if n[2]=="provider"]; nets=[n for n in nodes if n[2]!="provider"]
    pos={}
    for i,n in enumerate(prov):
        a=2*np.pi*i/max(1,len(prov)); pos[n[0]]=(np.cos(a),np.sin(a))
    for i,n in enumerate(nets):
        a=2*np.pi*i/max(1,len(nets)); pos[n[0]]=(.45*np.cos(a),.45*np.sin(a))
    ex=[]; ey=[]
    for a,b in edges:
        if a in pos and b in pos:
            x0,y0=pos[a]; x1,y1=pos[b]; ex += [x0,x1,None]; ey += [y0,y1,None]
    edge=go.Scatter(x=ex,y=ey,mode="lines",line=dict(width=1,color="#888"),hoverinfo="none")
    xs=[]; ys=[]; labels=[]; colors=[]; sizes=[]
    for id,label,typ,risk,band in nodes:
        x,y=pos[id]; xs.append(x); ys.append(y); labels.append(label)
        colors.append("#dc3545" if band=="Red" else "#ffc107" if band=="Amber" else "#28a745" if band=="Green" else "#005eb8")
        sizes.append(20+20*risk if typ=="provider" else 25)
    node=go.Scatter(x=xs,y=ys,mode="markers+text",text=labels,textposition="top center",
                    marker=dict(color=colors,size=sizes,line=dict(width=1,color="white")),
                    hoverinfo="text")
    fig=go.Figure([edge,node])
    fig.update_layout(height=650,showlegend=False,margin=dict(l=10,r=10,t=30,b=10),
                      xaxis=dict(showgrid=False,zeroline=False,showticklabels=False),
                      yaxis=dict(showgrid=False,zeroline=False,showticklabels=False))
    return fig

st.sidebar.header("Controls")
uploaded=st.sidebar.file_uploader("Upload provider CSV", type=["csv"])
raw=pd.read_csv(uploaded) if uploaded else load_data()
raw=ensure(raw)
amber=st.sidebar.slider("Amber Threshold", .30,.90,AMBER_DEFAULT,.01)
red=st.sidebar.slider("Red Threshold", .50,1.20,RED_DEFAULT,.01)
df=score(raw, amber, red)
region=st.sidebar.selectbox("Region", ["All"]+sorted(df.region.astype(str).unique()))
band=st.sidebar.selectbox("Risk Band", ["All","Red","Amber","Green"])
decision=st.sidebar.selectbox("Payment Decision", ["All"]+sorted(df.payment_decision.unique()))
f=df.copy()
if region!="All": f=f[f.region==region]
if band!="All": f=f[f.risk_band==band]
if decision!="All": f=f[f.payment_decision==decision]

tabs=st.tabs(["Executive Summary","GIS Risk Map","Network Visuals","Provider Queue","Provider Detail","Audit Workplan","Methodology"])

with tabs[0]:
    st.header("Executive Summary")
    c1,c2,c3,c4,c5=st.columns(5)
    c1.metric("Providers", len(f))
    c2.metric("Mean Risk", f"{f.risk_score.mean():.3f}" if len(f) else "0")
    c3.metric("Red Providers", int((f.risk_band=="Red").sum()))
    c4.metric("Network Flags", int((f.network_flag!="No network flag").sum()))
    c5.metric("Payment at Risk", f"${f.payment_at_risk.sum():,.0f}")
    st.subheader("Risk Distribution")
    st.bar_chart(f.risk_band.value_counts().reindex(["Red","Amber","Green"]).fillna(0))
    st.subheader("Average Risk by Region")
    st.bar_chart(f.groupby("region").risk_score.mean().sort_values(ascending=False))

with tabs[1]:
    st.header("GIS Provider Risk Map")
    mode=st.radio("Map View", ["All Providers","Red/High Risk Only","Heatmap"], horizontal=True)
    risk_map(f if mode=="All Providers" else f[f.risk_band=="Red"] if mode=="Red/High Risk Only" else f, heat=(mode=="Heatmap"))
    st.subheader("Geographic Hotspots")
    st.dataframe(f.groupby(["region","risk_band"], as_index=False).agg(providers=("provider_id","count"),avg_risk=("risk_score","mean"),payment_at_risk=("payment_at_risk","sum")).sort_values("avg_risk", ascending=False), use_container_width=True)

with tabs[2]:
    st.header("Network Fraud Visualization")
    st.plotly_chart(network_fig(f, st.slider("Max provider nodes",10,60,40)), use_container_width=True)
    st.subheader("Top Network-Risk Providers")
    st.dataframe(f.sort_values(["network_risk_score","risk_score"], ascending=False)[["provider_id","provider_name","region","risk_score","risk_band","network_risk_score","network_flag","shared_address_group","shared_bank_group","shared_staff_group","payment_decision"]].head(35), use_container_width=True)

with tabs[3]:
    st.header("Provider Risk Queue")
    cols=["provider_id","provider_name","region","city","zip_code","lat","lon","risk_score","risk_band","payment_decision","payment_amount_current","payment_at_risk","risk_change","trend_flag","network_risk_score","network_flag","recommended_action","recommended_SLA_days","top_reasons"]
    st.dataframe(f.sort_values(["risk_score","network_risk_score"], ascending=False)[cols], use_container_width=True, height=520)

with tabs[4]:
    st.header("Provider Detail")
    ids=f.sort_values("risk_score",ascending=False).provider_id.tolist()
    if ids:
        pid=st.selectbox("Provider", ids)
        p=f[f.provider_id==pid].iloc[0]
        c1,c2,c3,c4=st.columns(4)
        c1.metric("Risk Score", f"{p.risk_score:.3f}"); c2.metric("Band", p.risk_band); c3.metric("Network", f"{p.network_risk_score:.3f}"); c4.metric("Decision", p.payment_decision)
        st.write(f"**Location:** {p.provider_address}, {p.city}, {p.state} {p.zip_code}")
        st.write(f"**Action:** {p.recommended_action}")
        st.write(f"**Reasons:** {p.top_reasons}")
        st.write(f"**Network Flag:** {p.network_flag}")
        risk_map(pd.DataFrame([p]))

with tabs[5]:
    st.header("Audit Workplan")
    wp=f[["provider_id","provider_name","region","city","zip_code","risk_band","payment_decision","network_flag","recommended_SLA_days","recommended_action","top_reasons"]].copy()
    wp["audit_priority"]=np.select([wp.risk_band.eq("Red"),wp.risk_band.eq("Amber")],["1 - Immediate","2 - Desk Review"],"3 - Routine")
    st.dataframe(wp.sort_values(["audit_priority","recommended_SLA_days"]), use_container_width=True, height=420)
    st.download_button("Download scored provider queue CSV", f.to_csv(index=False).encode("utf-8"), "scored_provider_queue_v3.csv", "text/csv")
    st.download_button("Download audit workplan CSV", wp.to_csv(index=False).encode("utf-8"), "audit_workplan_v3.csv", "text/csv")
    st.download_button("Download GIS-ready provider CSV", f.dropna(subset=["lat","lon"]).to_csv(index=False).encode("utf-8"), "gis_provider_risk_file.csv", "text/csv")

with tabs[6]:
    st.header("Methodology")
    st.markdown("""
### V3 Additions
- GIS provider risk map using `lat` and `lon`
- High-risk hotspot view
- Risk heatmap
- Network graph based on shared address, shared bank account, and shared staff groups
- Exportable GIS-ready and audit workplan files

### Production Data Needed
For GIS: provider address, ZIP code, latitude, longitude.  
For network: shared address group, shared bank group, shared staff group, cross-program flags.

### Governance Note
This is a decision-support prototype. Enforcement use should include legal review, due process safeguards, human review, and data validation.
""")
    st.code(f"Python: {sys.version}\\nPlatform: {platform.platform()}\\nStreamlit: {st.__version__}\\nPandas: {pd.__version__}\\nNumPy: {np.__version__}")
