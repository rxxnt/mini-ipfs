SELECT part.pos,
       part.cid AS block_cid,
       octet_length(b.payload) AS bytes,
       encode(sha256(b.payload), 'hex') = part.cid AS block_ok,
       encode(sha256(m.payload), 'hex') = m.cid AS manifest_ok
FROM manifests AS m
CROSS JOIN LATERAL jsonb_array_elements_text(
    convert_from(m.payload, 'UTF8')::jsonb -> 'chunks'
) WITH ORDINALITY AS part(cid, pos)
LEFT JOIN blocks AS b ON b.cid = part.cid
WHERE m.cid = :'cid'
ORDER BY part.pos;
