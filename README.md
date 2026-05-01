# CFIPS V3: GIS + Network Fraud Intelligence

Adds GIS provider risk maps, high-risk hotspot maps, heatmap view, and network fraud visualization to the CCAP Fraud Intelligence & Prevention System.

## Run
```bash
pip install -r requirements.txt
streamlit run app.py
```

## Key fields
GIS: `lat`, `lon`, `provider_address`, `city`, `state`, `zip_code`  
Network: `shared_address_group`, `shared_bank_group`, `shared_staff_group`, related counts.

## Outputs
- scored provider queue CSV
- audit workplan CSV
- GIS-ready provider risk CSV
