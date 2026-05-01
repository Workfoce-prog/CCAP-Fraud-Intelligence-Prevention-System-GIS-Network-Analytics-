-- GIS + network layer template
SELECT
  b.*,
  g.provider_address, g.city, g.state, g.zip_code, g.lat, g.lon,
  a.shared_address_group, a.shared_address_count,
  k.shared_bank_group, k.shared_bank_account_count,
  s.shared_staff_group, s.shared_staff_count
FROM provider_base_scoring_table b
LEFT JOIN provider_geocoded_locations g ON b.provider_id = g.provider_id
LEFT JOIN provider_address_network a ON b.provider_id = a.provider_id
LEFT JOIN provider_bank_network k ON b.provider_id = k.provider_id
LEFT JOIN provider_staff_network s ON b.provider_id = s.provider_id;
