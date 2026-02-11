import streamlit as st
import pandas as pd
import os
import re
import sys

# ==========================================
# 1. CONFIGURATION
# ==========================================
CBAM_PHASE_IN_REDUCTION = {
    2026: 0.025, 2027: 0.05, 2028: 0.10, 2029: 0.225, 
    2030: 0.485, 2031: 0.61, 2032: 0.735, 2033: 0.86, 2034: 1.00
}

# Standard defaults for yield (Consumption Factor)
# 72xx = 1.0 (It IS the steel)
# 73xx = 1.1 (It is MADE of steel, with scrap loss)
def get_default_yield(cn_code):
    if cn_code.startswith("73"): return 1.10 # Steel Articles
    if cn_code.startswith("76") and not cn_code.startswith("7601"): return 1.10 # Alu Articles
    return 1.00 # Default for Raw Materials (72xx, 25xx, etc.)

ROUTE_DESCRIPTIONS = {
    "A": "Grey clinker / cement",
    "B": "White clinker / cement",
    "C": "Carbon Steel (BF/BOF)",
    "D": "Carbon Steel (DRI/EAF)",
    "E": "Carbon Steel (Scrap/EAF)",
    "F": "Low alloy Steel (BF/BOF)",
    "G": "Low alloy Steel (DRI/EAF)",
    "H": "Low alloy Steel (Scrap/EAF)",
    "J": "High alloy Steel (EAF)",
    "K": "Primary Aluminium",
    "L": "Secondary Aluminium",
    "DEFAULT": "Standard/General Benchmark"
}

BENCHMARK_FILE = "cbam-benchmarks.csv"
DEFAULTS_FILE = "cbam_defaults.csv"

# ==========================================
# 2. ENGINE LOGIC
# ==========================================
class BenchmarkDatabase:
    def __init__(self, csv_path):
        self.data = {} 
        self.cn_list = []
        
        if not os.path.exists(csv_path):
            st.error(f"CRITICAL: '{csv_path}' missing.")
            return

        try:
            df = pd.read_csv(csv_path, sep=';', encoding='latin-1', on_bad_lines='skip')
            for index, row in df.iterrows():
                try:
                    cn_raw = str(row[0])
                    cn_code = ''.join(filter(str.isdigit, cn_raw))
                    if len(cn_code) < 4: continue

                    val_raw = str(row[1]).strip()
                    val_match = re.search(r'([0-9]+,[0-9]+|[0-9]+\.[0-9]+|[0-9]+)', val_raw)
                    if not val_match: continue
                    val = float(val_match.group(0).replace(',', '.'))
                    
                    tag_match = re.search(r'\(([A-Z0-9]+)\)', val_raw)
                    tag = tag_match.group(1) if tag_match else "DEFAULT"

                    if cn_code not in self.data: 
                        self.data[cn_code] = {}
                        self.cn_list.append(cn_code)
                    
                    if tag in self.data[cn_code]:
                        self.data[cn_code][tag] = min(self.data[cn_code][tag], val)
                    else:
                        self.data[cn_code][tag] = val
                except: continue
        except Exception as e:
            st.error(f"Bench DB Error: {e}")

    def get_benchmark(self, cn_code, route_tag="DEFAULT"):
        cn = str(cn_code).strip()
        tag = str(route_tag).strip().upper()
        
        variants = None
        if cn in self.data: variants = self.data[cn]
        elif len(cn) >= 6 and cn[:6] in self.data: variants = self.data[cn[:6]]
        elif len(cn) >= 4 and cn[:4] in self.data: variants = self.data[cn[:4]]
        
        if not variants: return 0.0, "No Benchmark Found"
        if tag in variants: return variants[tag], f"Tag ({tag})"
        if "DEFAULT" in variants: return variants["DEFAULT"], "Fallback to Default"
        return min(variants.values()), "Conservative Min"

    def find_siblings(self, cn_prefix):
        prefix = str(cn_prefix)[:4]
        matches = [c for c in self.cn_list if c.startswith(prefix)]
        return sorted(matches)

class DefaultValueDatabase:
    def __init__(self, csv_path):
        self.data = []
        if not os.path.exists(csv_path):
            st.error(f"CRITICAL: '{csv_path}' missing.")
            return

        try:
            df = pd.read_csv(csv_path, sep=';', encoding='latin-1', dtype=str, on_bad_lines='skip')
            df.columns = df.columns.str.strip()
            
            col_cn = next((c for c in df.columns if 'CN Code' in c), 'Product CN Code')
            col_country = next((c for c in df.columns if 'Country' in c), 'Country')
            col_route = next((c for c in df.columns if 'route' in c.lower()), df.columns[-1])
            
            cols_year = {
                2026: next((c for c in df.columns if '2026' in c), None),
                2027: next((c for c in df.columns if '2027' in c), None),
                2028: next((c for c in df.columns if '2028' in c), None)
            }

            for _, row in df.iterrows():
                try:
                    route_raw = str(row[col_route])
                    route_match = re.search(r'\(([A-Z])\)', route_raw)
                    route_tag = route_match.group(1) if route_match else "UNKNOWN"

                    entry = {
                        'country': str(row[col_country]).strip().lower(),
                        'cn_code': ''.join(filter(str.isdigit, str(row[col_cn]))),
                        'route_tag': route_tag
                    }
                    for year, col in cols_year.items():
                        if col:
                            match = re.search(r'([0-9]+[.,][0-9]+|[0-9]+)', str(row[col]))
                            entry[year] = float(match.group(0).replace(',', '.')) if match else 0.0
                    self.data.append(entry)
                except: continue
        except Exception as e:
            st.error(f"Default DB Error: {e}")

    def get_default_see(self, cn, country, year):
        target_cn = str(cn).strip()
        target_country = str(country).strip().lower()
        lookup_year = min(year, 2028)
        
        def search(c, cntry):
            for row in self.data:
                if row['cn_code'] == c and row['country'] == cntry:
                    return row.get(lookup_year, 0.0), row['route_tag']
            return 0.0, None

        val, tag = search(target_cn, target_country)
        if val > 0: return val, tag, "Exact Match"
        if len(target_cn) >= 6:
            val, tag = search(target_cn[:6], target_country)
            if val > 0: return val, tag, "6-digit Parent"
        if len(target_cn) >= 4:
            val, tag = search(target_cn[:4], target_country)
            if val > 0: return val, tag, "4-digit Parent"
            
        val, tag = search(target_cn, "other countries and territories")
        return val, tag, "Global Fallback" if val > 0 else "Not Found"

def calculate_liability_logic(year, cn, qty, see, price, route_tag, db_bench, yield_factor):
    reduction_rate = CBAM_PHASE_IN_REDUCTION.get(year, 1.0)
    benchmark, note = db_bench.get_benchmark(cn, route_tag)
    
    # FREE ALLOCATION LOGIC
    # Adjusted Quantity = Quantity * Yield (e.g. 1000 Screws * 1.1 = 1100 Steel)
    # Free Alloc = Benchmark * Adjusted_Quantity * Free_Factor
    
    adjusted_quantity = qty * yield_factor
    free_alloc_factor = max(0.0, 1.0 - reduction_rate)
    
    total_free_alloc = benchmark * adjusted_quantity * free_alloc_factor
    
    # LIABILITY LOGIC
    total_embedded = see * qty # Emissions based on actual import mass
    
    payable = max(0.0, total_embedded - total_free_alloc)
    cost = payable * price
    
    return [benchmark, note, f"{reduction_rate*100}%", f"{free_alloc_factor*100:.1f}%", payable, cost, total_free_alloc]

# ==========================================
# 3. UI
# ==========================================
st.set_page_config(page_title="CBAM Cost Estimator", page_icon="💶", layout="wide")
st.markdown("""<style>html, body, [class*="css"] {font-size: 18px;} .stTextInput>label, .stNumberInput>label, .stSelectbox>label {font-size: 20px !important; font-weight: bold;} h1 {font-size: 42px !important;} [data-testid="column"]:nth-of-type(2) {background-color: #f8f9fa; padding: 20px; border-radius: 10px; border-left: 2px solid #e9ecef;}</style>""", unsafe_allow_html=True)

@st.cache_resource
def load_data(): return BenchmarkDatabase(BENCHMARK_FILE), DefaultValueDatabase(DEFAULTS_FILE)

try: db_bench, db_defaults = load_data()
except: st.stop()

st.title("💶 CBAM Financial Estimator")
st.markdown("---")

st.sidebar.header("Global Settings")
ets_price = st.sidebar.number_input("EU ETS Price (€/tCO2)", value=85.0, step=1.0)
reporting_year = st.sidebar.selectbox("Reporting Year", [2026, 2027, 2028, 2029, 2030, 2031, 2032, 2033, 2034])

col_left, col_right = st.columns([1, 1], gap="large")

with col_left:
    st.header("1. Import Details")
    
    # 1. Product ID
    st.subheader("Import Data")
    cn_code = st.text_input("CN Code (8-digit)", value="72131000", help="Try 7213 (Wire Rod) vs 7318 (Screws)")
    
    # 2. Country
    if db_defaults.data:
        unique = set(d['country'].title() for d in db_defaults.data)
        countries = sorted(list(unique))
        priority = ['China', 'India', 'Turkey', 'United States', 'Vietnam', 'United Kingdom', 'South Korea']
        final_list = [c for c in priority if c in countries] + [c for c in countries if c not in priority]
    else: final_list = ["China", "India", "Other"]
    country_origin = st.selectbox("Country of Origin", final_list)
    
    # 3. Quantity
    quantity = st.number_input("Quantity Imported (tonnes)", value=1000.0, step=100.0)

    # --- BENCHMARK LOGIC ---
    st.subheader("Benchmark Settings")
    
    # Check if benchmark exists
    test_bench, _ = db_bench.get_benchmark(cn_code)
    final_benchmark_cn = cn_code
    
    if test_bench == 0:
        # Check Siblings
        siblings = db_bench.find_siblings(cn_code)
        if siblings:
            st.warning(f"⚠️ Exact benchmark not found for {cn_code}.")
            st.success(f"💡 Found related benchmarks. Select correct product family:")
            selected_sibling = st.selectbox("Use Benchmark for:", siblings)
            final_benchmark_cn = selected_sibling
        else:
            # Manual Proxy
            st.warning("⚠️ No benchmark found (Complex Good?). Select Precursor Proxy:")
            proxies = {
                "7207 - Crude Steel (Slabs/Billets)": "7207",
                "7201 - Pig Iron": "7201",
                "7601 - Unwrought Aluminium": "7601",
                "2523 - Cement Clinker": "2523",
                "3102 - Urea/Ammonia": "3102"
            }
            proxy_display = st.selectbox("Proxy Precursor:", list(proxies.keys()))
            final_benchmark_cn = proxies[proxy_display]
    
    # --- SMART YIELD LOGIC (THE FIX) ---
    default_yield = get_default_yield(cn_code)
    
    if default_yield > 1.0:
        st.info(f"⚙️ **Complex Good Detected (73xx/76xx):** Yield set to {default_yield} to account for manufacturing loss.")
    else:
        st.caption("⚙️ **Simple Good (72xx):** Yield set to 1.0 (Direct Import).")
        
    yield_factor = st.number_input("Yield / Consumption Factor", value=default_yield, step=0.01, min_value=0.1, help="Ratio of Precursor consumed per ton of Import.")

    # --- ROUTE LOGIC ---
    st.subheader("Production Route")
    valid_tags = []
    l_cn = final_benchmark_cn.strip()
    
    if l_cn in db_bench.data: valid_tags = list(db_bench.data[l_cn].keys())
    elif len(l_cn)>=6 and l_cn[:6] in db_bench.data: valid_tags = list(db_bench.data[l_cn[:6]].keys())
    
    if valid_tags:
        opts = [f"{t} - {ROUTE_DESCRIPTIONS.get(t, 'Unknown')}" for t in valid_tags]
        if "DEFAULT" not in valid_tags: opts.append("DEFAULT - Standard")
    else:
        opts = [f"{t} - {d}" for t, d in ROUTE_DESCRIPTIONS.items()]
        
    sel_route = st.selectbox("Production Technology", opts)
    route_tag = sel_route.split(" - ")[0]

    # Emissions Logic
    st.subheader("Emissions Intensity")
    src = st.radio("Source:", ["Actual Data", "Default Value"], horizontal=True)
    
    val_to_fill = 2.50
    input_disabled = False

    if src == "Default Value":
        val, def_route, match_type = db_defaults.get_default_see(cn_code, country_origin, reporting_year)
        if val > 0:
            if def_route != "UNKNOWN" and route_tag != "DEFAULT" and def_route != route_tag:
                st.error(f"⛔ ROUTE MISMATCH: Default is {def_route}, Selected {route_tag}. Enter Actuals.")
                val_to_fill = 0.0
                input_disabled = False
            else:
                st.success(f"✅ Found Default ({match_type}): {val:.3f}")
                val_to_fill = val
                input_disabled = True
        else:
            st.error("❌ No default found. Enter manually.")
            val_to_fill = 0.0
            input_disabled = False
    
    spec_em = st.number_input("Specific Emissions", value=val_to_fill, disabled=input_disabled)
    
    st.markdown("###")
    calc = st.button("CALCULATE LIABILITY ➡️", type="primary", use_container_width=True)

with col_right:
    st.header("2. Results")
    
    if calc:
        if spec_em <= 0: st.error("Emission Factor must be > 0")
        else:
            res = calculate_liability_logic(reporting_year, final_benchmark_cn, quantity, spec_em, ets_price, route_tag, db_bench, yield_factor)
            
            benchmark_val = res[0]
            total_free = res[6]
            payable = res[4]
            cost = res[5]
            
            st.markdown(f"""
            <div style="background-color: #e3f2fd; padding: 20px; border-radius: 10px; border: 1px solid #90caf9;">
                <h3 style="margin:0; color: #1565c0;">Estimated Cost</h3>
                <h1 style="margin:0; color: #0d47a1; font-size: 56px;">€ {cost:,.2f}</h1>
                <p style="margin:0; font-size: 20px;">Tax per Ton: <b>€ {cost/quantity:.2f}</b></p>
            </div>
            """, unsafe_allow_html=True)
            
            st.markdown("###")
            c1, c2 = st.columns(2)
            c1.metric("Payable Emissions", f"{payable:.2f} tCO2")
            c2.metric("Benchmark Used", f"{benchmark_val:.3f} tCO2/t")
            if yield_factor != 1.0: c2.caption(f"Yield Multiplier: {yield_factor}x")
            
            st.markdown("### 📝 Calculation Logic")
            st.markdown(f"""
            1. **Embedded Emissions:** `{quantity:,.0f} t` × `{spec_em:.3f} SEE` = **{quantity*spec_em:,.1f} tCO2**
            
            2. **Free Allocation Credit:**
               * Benchmark: `{benchmark_val:.3f}` (Based on {final_benchmark_cn})
               * Eligible Mass: `{quantity:,.0f} t` × `{yield_factor}` (Yield) = **{quantity*yield_factor:,.0f} t**
               * Phase-In Adjustment: `{res[3]}` (Free Rate)
               * **Total Credit:** `{total_free:,.1f} tCO2`
            
            3. **Net Liability:** `{quantity*spec_em:,.1f}` - `{total_free:,.1f}` = **{payable:,.1f} Payable tCO2**
            """)
    else:
        st.info("👈 Enter details to calculate.")
        for _ in range(10): st.write("")
