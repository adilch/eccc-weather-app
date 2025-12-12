import streamlit as st
import pandas as pd
import requests
import io
from datetime import date, timedelta
import folium
from streamlit_folium import st_folium
from folium.plugins import MarkerCluster
import concurrent.futures
import plotly.express as px

# --- CONFIGURATION ---
st.set_page_config(page_title="ECCC Data Downloader Pro", layout="wide")

st.title("Canadian Climate Data Downloader🍁")

# --- SESSION STATE INITIALIZATION ---
if 'selected_station_id' not in st.session_state:
    st.session_state.selected_station_id = None
if 'u_climate_id' not in st.session_state:
    st.session_state.u_climate_id = ""
if 'u_search_mode' not in st.session_state:
    st.session_state.u_search_mode = "Station Name"

if 'weather_data' not in st.session_state:
    st.session_state.weather_data = None
if 'weather_meta' not in st.session_state:
    st.session_state.weather_meta = {}

# --- HELPER FUNCTIONS ---
@st.cache_data(show_spinner=False)
def load_station_inventory():
    """
    Robust loader that:
    1. Dynamically finds the header row.
    2. Strictly targets 'Decimal Degrees' for Lat/Lon to avoid duplicate columns.
    """
    url = "https://collaboration.cmc.ec.gc.ca/cmc/climate/Get_More_Data_Plus_de_donnees/Station%20Inventory%20EN.csv"
    
    try:
        # 1. Download raw content first
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        raw_text = r.content.decode('latin-1')
        
        # 2. Find the header row dynamically
        lines = raw_text.split('\n')
        header_row_index = 0
        for i, line in enumerate(lines[:20]):
            if "Climate ID" in line:
                header_row_index = i
                break
        
        # 3. Read CSV
        df = pd.read_csv(io.StringIO(raw_text), skiprows=header_row_index)
        
        # 4. Rename Columns (STRICT MAPPING)
        clean_map = {}
        for col in df.columns:
            c = col.strip()
            if c == 'Name': clean_map[col] = 'Name'
            elif c == 'Province': clean_map[col] = 'Province'
            elif c == 'Climate ID': clean_map[col] = 'ClimateID'
            elif c == 'Station ID': clean_map[col] = 'StationID'
            elif c == 'First Year': clean_map[col] = 'StartYear'
            elif c == 'Last Year': clean_map[col] = 'EndYear'
            elif c == 'HLY First Year': clean_map[col] = 'HLY_Start'
            elif c == 'HLY Last Year': clean_map[col] = 'HLY_End'
            elif c == 'DLY First Year': clean_map[col] = 'DLY_Start'
            elif c == 'DLY Last Year': clean_map[col] = 'DLY_End'
            elif c == 'MLY First Year': clean_map[col] = 'MLY_Start'
            elif c == 'MLY Last Year': clean_map[col] = 'MLY_End'
            # FIX: Only map if it contains "Decimal" to avoid grabbing multiple Lat columns
            elif "Latitude" in c and "Decimal" in c: clean_map[col] = 'Lat'
            elif "Longitude" in c and "Decimal" in c: clean_map[col] = 'Lon'

        df = df.rename(columns=clean_map)
        
        # 5. Clean Data Types
        if 'StationID' in df.columns:
            df = df.dropna(subset=['StationID'])
            df['StationID'] = df['StationID'].astype(float).astype(int).astype(str)
            
        if 'ClimateID' in df.columns:
            df['ClimateID'] = df['ClimateID'].astype(str)

        # 6. Ensure Lat/Lon are unique and float (remove duplicates if any somehow slipped through)
        df = df.loc[:, ~df.columns.duplicated()]
        
        return df

    except Exception as e:
        return pd.DataFrame({'Error': [str(e)]})

def fetch_single_csv(args):
    station_id, year, timeframe, month = args
    base_url = "https://climate.weather.gc.ca/climate_data/bulk_data_e.html"
    params = {
        "format": "csv", "stationID": station_id, "Year": year, "Month": month,
        "Day": 1, "timeframe": timeframe, "submit": "Download+Data"
    }
    try:
        r = requests.get(base_url, params=params, timeout=10)
        r.raise_for_status()
        if "<!DOCTYPE html>" in r.text or "<html>" in r.text: return None
        return pd.read_csv(io.StringIO(r.content.decode('utf-8', errors='replace')))
    except:
        return None

# --- SIDEBAR: SEARCH & MAP ---
st.sidebar.header("1. Find Station")

with st.spinner("Updating Station Inventory..."):
    inventory_df = load_station_inventory()

if not inventory_df.empty and 'Error' in inventory_df.columns:
    st.error(f"Inventory Error: {inventory_df['Error'].iloc[0]}")
    inventory_df = pd.DataFrame()

selected_row = None

if not inventory_df.empty:
    tab_search, tab_map = st.sidebar.tabs(["🔍 Search", "🗺️ Map"])

    with tab_search:
        modes = ["Station Name", "Climate ID"]
        curr_idx = modes.index(st.session_state.u_search_mode) if st.session_state.u_search_mode in modes else 0
        search_mode = st.radio("Search By:", modes, index=curr_idx)
        
        if search_mode != st.session_state.u_search_mode:
            st.session_state.u_search_mode = search_mode
            st.rerun()

        filtered_df = pd.DataFrame()
        
        if st.session_state.u_search_mode == "Station Name":
            q = st.text_input("Name (e.g. 'Banff')", value="")
            if q: 
                filtered_df = inventory_df[inventory_df['Name'].astype(str).str.contains(q, case=False, na=False)]
        else:
            q_input = st.text_input("Climate ID", value=st.session_state.u_climate_id)
            if q_input != st.session_state.u_climate_id: 
                st.session_state.u_climate_id = q_input
            if st.session_state.u_climate_id:
                filtered_df = inventory_df[inventory_df['ClimateID'].str.contains(st.session_state.u_climate_id, na=False)]

        if not filtered_df.empty:
            filtered_df['label'] = filtered_df['Name'] + " (" + filtered_df['ClimateID'] + ")"
            options = filtered_df['label'].unique()
            sel_label = st.selectbox("Select Station", options=options)
            
            if sel_label:
                selected_row = filtered_df[filtered_df['label'] == sel_label].iloc[0]
                st.session_state.selected_station_id = selected_row['StationID']
        elif (st.session_state.u_search_mode == "Climate ID" and st.session_state.u_climate_id) or \
             (st.session_state.u_search_mode == "Station Name" and 'q' in locals() and q):
             st.sidebar.warning("No stations found.")

    with tab_map:
        st.markdown("Select a province.")
        provinces = sorted(inventory_df['Province'].unique())
        idx = provinces.index("ALBERTA") if "ALBERTA" in provinces else 0
        sel_prov = st.selectbox("Province", provinces, index=idx)
        
        map_df = inventory_df[inventory_df['Province'] == sel_prov]
        
        if not map_df.empty and 'Lat' in map_df.columns and 'Lon' in map_df.columns:
            # FIX: Ensure Lat/Lon are strictly numeric before mapping
            map_df = map_df.dropna(subset=['Lat', 'Lon'])
            
            m = folium.Map(location=[map_df['Lat'].mean(), map_df['Lon'].mean()], zoom_start=5)
            
            marker_cluster = MarkerCluster().add_to(m)
            
            for _, row in map_df.iterrows():
                folium.CircleMarker(
                    location=[row['Lat'], row['Lon']],
                    radius=6,
                    color="#3186cc",
                    fill=True,
                    fill_color="#3186cc",
                    fill_opacity=0.7,
                    tooltip=f"{row['Name']} ({row['ClimateID']})" 
                ).add_to(marker_cluster)

            map_output = st_folium(m, height=300, width=280)

            if map_output['last_object_clicked']:
                c_lat = map_output['last_object_clicked']['lat']
                c_lng = map_output['last_object_clicked']['lng']
                
                match = map_df[
                    (map_df['Lat'].sub(c_lat).abs() < 0.0001) & 
                    (map_df['Lon'].sub(c_lng).abs() < 0.0001)
                ]
                
                if not match.empty:
                    match_row = match.iloc[0]
                    if match_row['ClimateID'] != st.session_state.u_climate_id:
                        st.session_state.u_search_mode = "Climate ID"
                        st.session_state.u_climate_id = match_row['ClimateID']
                        st.session_state.selected_station_id = match_row['StationID']
                        st.rerun()

# --- RE-SYNC ---
if st.session_state.selected_station_id and not inventory_df.empty:
    match = inventory_df[inventory_df['StationID'] == st.session_state.selected_station_id]
    if not match.empty:
        selected_row = match.iloc[0]

# --- MAIN DISPLAY ---
if selected_row is not None:
    st.subheader(f"📍 {selected_row['Name']} ({selected_row['Province']})")
    
    with st.expander("Station Metadata", expanded=True):
        c1, c2 = st.columns(2)
        c1.metric("Climate ID", selected_row['ClimateID'])
        c1.metric("Internal ID", selected_row['StationID'])
        def get_range(prefix):
            s, e = selected_row.get(f'{prefix}_Start'), selected_row.get(f'{prefix}_End')
            return f"{int(s)} - {int(e)}" if pd.notna(s) and pd.notna(e) else "N/A"
        c2.write(f"**Hourly:** {get_range('HLY')}")
        c2.write(f"**Daily:** {get_range('DLY')}")
        c2.write(f"**Monthly:** {get_range('MLY')}")

    st.divider()
    
    st.header("2. Select Data Range")
    col_type, col_dates = st.columns([1, 2])
    
    with col_type:
        freq = st.selectbox("Frequency", ["Hourly", "Daily", "Monthly"], index=1)
        freq_map = {"Hourly": 1, "Daily": 2, "Monthly": 3}
        
    with col_dates:
        today = date.today()
        station_end_year = selected_row.get('DLY_End')
        if pd.isna(station_end_year): default_end = today
        else: default_end = min(date(int(station_end_year), 12, 31), today)
        
        default_start = default_end - timedelta(days=365)
        date_range = st.date_input("Select Start and End Date", value=(default_start, default_end), min_value=date(1840, 1, 1), max_value=today)

    # --- ACTION BUTTONS ---
    st.markdown("### Actions")
    col_btn_fetch, col_btn_dl = st.columns([1, 3])
    
    with col_btn_fetch:
        fetch_clicked = st.button("Fetch & Stitch Data", type="primary", use_container_width=True)

    if fetch_clicked:
        if len(date_range) != 2:
            st.error("Please select both a Start Date and an End Date.")
        else:
            start_date, end_date = date_range
            internal_id = selected_row['StationID']
            timeframe_code = freq_map[freq]
            
            chunks_to_fetch = []
            if freq == "Hourly":
                curr = start_date.replace(day=1)
                while curr <= end_date:
                    chunks_to_fetch.append((internal_id, curr.year, timeframe_code, curr.month))
                    if curr.month == 12: curr = date(curr.year + 1, 1, 1)
                    else: curr = date(curr.year, curr.month + 1, 1)
            else:
                for y in range(start_date.year, end_date.year + 1):
                    chunks_to_fetch.append((internal_id, y, timeframe_code, 1))

            total_files = len(chunks_to_fetch)
            all_dfs = []
            
            prog_bar = st.progress(0, text="Starting download...")
            
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                future_to_chunk = {executor.submit(fetch_single_csv, chunk): chunk for chunk in chunks_to_fetch}
                
                completed_count = 0
                for future in concurrent.futures.as_completed(future_to_chunk):
                    result = future.result()
                    if result is not None and not result.empty:
                        all_dfs.append(result)
                    completed_count += 1
                    prog_bar.progress(completed_count / total_files, text=f"Downloading file {completed_count}/{total_files}...")

            prog_bar.empty()

            if all_dfs:
                full_df = pd.concat(all_dfs, ignore_index=True)
                date_col = [c for c in full_df.columns if "Date/Time" in c]
                if date_col:
                    date_col = date_col[0]
                    full_df[date_col] = pd.to_datetime(full_df[date_col])
                    mask = (full_df[date_col].dt.date >= start_date) & (full_df[date_col].dt.date <= end_date)
                    final_df = full_df.loc[mask].copy()
                    
                    st.session_state.weather_data = final_df
                    st.session_state.weather_meta = {
                        "name": selected_row['Name'],
                        "climate_id": selected_row['ClimateID'],
                        "start": start_date,
                        "end": end_date,
                        "freq": freq
                    }
                    st.success("✅ Download Complete!")
                    st.rerun()
                else:
                    st.error("Could not find Date column.")
            else:
                st.error("No data found for the selected period.")

    if st.session_state.weather_data is not None:
        with col_btn_dl:
            f_name = f"{st.session_state.weather_meta['name']}_RAW.csv"
            csv = st.session_state.weather_data.to_csv(index=False).encode('utf-8')
            st.download_button("📥 Download Raw CSV", data=csv, file_name=f_name, mime="text/csv", use_container_width=True)

    if st.session_state.weather_data is not None:
        final_df = st.session_state.weather_data
        meta = st.session_state.weather_meta
        date_col = [c for c in final_df.columns if "Date/Time" in c][0]

        st.divider()
        st.markdown(f"### 📊 Analysis: {meta['name']}")

        tab_process, tab_viz, tab_raw = st.tabs(["⚙️ Data Processing", "📈 Visualization", "📄 Raw Data"])
        
        with tab_process:
            st.markdown("### 🛠️ Engineering Data Preparation")
            
            with st.expander("1. Gap Filling", expanded=True):
                enable_filling = st.checkbox("Enable Missing Data Interpolation", value=False, key="chk_enable_fill")
                filled_df = final_df.copy()
                if enable_filling:
                    fill_cols = [c for c in final_df.columns if any(x in c for x in ['Temp', 'Precip', 'Wind', 'Press'])]
                    c1, c2 = st.columns(2)
                    with c1: cols_to_fill = st.multiselect("Columns", fill_cols, default=[c for c in fill_cols if "Temp" in c], key="ms_fill")
                    with c2: gap_limit = st.slider("Max Gap", 1, 24, 6, key="sl_gap")
                    if cols_to_fill:
                        for c in cols_to_fill:
                            filled_df[c] = pd.to_numeric(filled_df[c], errors='coerce')
                            filled_df[c] = filled_df[c].interpolate(method='linear', limit=gap_limit)
                        st.success("✅ Gap filling applied.")
                else:
                    st.info("Using raw data.")

            with st.expander("2. Aggregation", expanded=True):
                if meta['freq'] == "Hourly":
                    if st.checkbox("Show Daily Aggregation", key="chk_agg"):
                        use_water_year = st.checkbox("Group by Water Year", value=False)
                        temp_agg = filled_df.copy().set_index(date_col)
                        if use_water_year: temp_agg['WaterYear'] = temp_agg.index.year + (temp_agg.index.month >= 10).astype(int)

                        agg_dict = {}
                        for c in temp_agg.columns:
                            c_l = c.lower()
                            if "temp" in c_l: 
                                temp_agg[c] = pd.to_numeric(temp_agg[c], errors='coerce')
                                agg_dict[c] = ['mean', 'min', 'max']
                            elif "precip" in c_l: 
                                temp_agg[c] = pd.to_numeric(temp_agg[c], errors='coerce')
                                agg_dict[c] = 'sum'
                            elif "wind" in c_l and "spd" in c_l: 
                                temp_agg[c] = pd.to_numeric(temp_agg[c], errors='coerce')
                                agg_dict[c] = 'mean'
                        
                        if agg_dict:
                            agg_df = temp_agg.resample('D').agg(agg_dict)
                            agg_df.columns = ['_'.join(col).strip() for col in agg_df.columns.values]
                            if use_water_year: agg_df['WaterYear'] = agg_df.index.year + (agg_df.index.month >= 10).astype(int)
                            agg_df = agg_df.reset_index().round(2)
                            st.dataframe(agg_df.head())
                            st.download_button("📥 Download Daily CSV", agg_df.to_csv(index=False).encode('utf-8'), f"DAILY_AGG_{meta['name']}.csv")
                else:
                    st.info("Requires Hourly data.")

            st.download_button("📥 Download Processed CSV", filled_df.to_csv(index=False).encode('utf-8'), f"{meta['name']}_PROCESSED.csv", "text/csv")

        with tab_viz:
            c_ctrl, _ = st.columns([1, 4])
            with c_ctrl: theme = st.selectbox("Theme", ["plotly_dark", "plotly_white", "ggplot2", "seaborn"], index=0)

            plot_df = filled_df 
            key_cols = [c for c in plot_df.columns if any(x in c for x in ['Temp', 'Precip', 'Wind'])]
            if key_cols:
                y_col = st.selectbox("Select Variable", key_cols, key="sb_plot_var")
                plot_df[y_col] = pd.to_numeric(plot_df[y_col], errors='coerce')
                fig = px.line(plot_df, x=date_col, y=y_col, title=f"{y_col}", template=theme)
                fig.update_xaxes(rangeslider_visible=True)
                st.plotly_chart(fig, use_container_width=True)

            wd_col = next((c for c in plot_df.columns if "Wind Dir" in c), None)
            ws_col = next((c for c in plot_df.columns if "Wind Spd" in c), None)
            if wd_col and ws_col:
                st.divider()
                st.subheader("Wind Rose")
                w_df = plot_df[[wd_col, ws_col]].copy()
                w_df[wd_col] = pd.to_numeric(w_df[wd_col], errors='coerce') * 10
                w_df[ws_col] = pd.to_numeric(w_df[ws_col], errors='coerce')
                w_df = w_df.dropna()
                if not w_df.empty:
                    bins = [0, 10, 20, 30, 40, 50, 1000]
                    labels = ['0-10 km/h', '10-20 km/h', '20-30 km/h', '30-40 km/h', '40-50 km/h', '>50 km/h']
                    w_df['Speed Range'] = pd.cut(w_df[ws_col], bins=bins, labels=labels, right=False)
                    
                    total = len(w_df)
                    wind_agg = w_df.groupby([wd_col, 'Speed Range']).size().reset_index(name='Frequency')
                    wind_agg['Percentage'] = (wind_agg['Frequency'] / total) * 100
                    
                    fig_wind = px.bar_polar(
                        wind_agg, r="Percentage", theta=wd_col, color="Speed Range", 
                        template=theme, color_discrete_sequence=px.colors.sequential.Plasma_r,
                        title=f"Wind Rose (Percentage Distribution) - {total} Obs",
                        hover_data={"Percentage":":.1f%"}
                    )
                    st.plotly_chart(fig_wind, use_container_width=True)

        with tab_raw:
            st.dataframe(final_df)

elif inventory_df.empty:
    st.info("Loading inventory...")
else:
    st.info("👈 Use the sidebar to search.")