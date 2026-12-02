<?php
// Souhrn návštěvnosti pro Sebastiánovo CRM – zašifrovaný, bez soukromého klíče z CRM je nečitelný.
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store, private');
header('X-Robots-Tag: noindex');
// Veřejný klíč – souhrn se šifruje, přečíst ho jde jen soukromým klíčem, který je v CRM. Na serveru žádné tajemství není.
$PUB = <<<'PEM'
-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA5FKI1xbH8jBJllfUZ8pw
kTK5928ThoV0B2dsjoiV7iyMa5JVDu+rs5bMkBSUAMZ+PgDL7dFpXvpd1cuTgQ0r
FnZk7wxxHe+7lXo72wMC96aIGkrfGxCJwi71qfEFhSri1fvbwgBAmKrkX1xcFO7/
tamizwapgdavGAqiAvuh3aWWZxuc81ZvqvDJDSIcExTQx4R8d0ss6cnEj85Ye66Z
AAfgTtC6M4uxDh95m2tlO3B79SWfwVLqy8soZBpNtiN18SBwD2RXeJJvzX+fKZlP
R5m9w7H9R+wzcXG95WDV1Tx8LMxVb4XT+dz4XnCIH36xcT05OIHYqedvpXB/askP
NQIDAQAB
-----END PUBLIC KEY-----
PEM;
date_default_timezone_set('Europe/Prague');
$dir = __DIR__ . '/data';
$today = date('Y-m-d');
$n = max(1, min(800, (int)($_GET['days'] ?? 100)));
$from = date('Y-m-d', strtotime('-29 days'));
$days = []; $pages = []; $refs = []; $dev = [];
foreach ((array)glob($dir . '/????-??-??.json') as $f) {
  $day = basename($f, '.json');
  $d = json_decode((string)@file_get_contents($f), true);
  if (!is_array($d)) continue;
  if ($day < $today && isset($d['v'])) {  // uzavřený den: hashe návštěvníků nahradí jen jejich počet
    $d['u'] = count($d['v']); unset($d['v']);
    @file_put_contents($f, json_encode($d, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES), LOCK_EX);
  }
  $u = isset($d['v']) ? count($d['v']) : (int)($d['u'] ?? 0);
  $days[$day] = ['d' => $day, 'v' => $u, 'pv' => (int)($d['pv'] ?? 0)];
  if ($day >= $from) {
    foreach ((array)($d['pages'] ?? []) as $k => $c) $pages[$k] = ($pages[$k] ?? 0) + $c;
    foreach ((array)($d['refs'] ?? []) as $k => $c) $refs[$k] = ($refs[$k] ?? 0) + $c;
    foreach ((array)($d['dev'] ?? []) as $k => $c) $dev[$k] = ($dev[$k] ?? 0) + $c;
  }
}
ksort($days);
$all = array_values($days);
arsort($pages); arsort($refs);
$top = function ($a) { $o = []; foreach (array_slice($a, 0, 15, true) as $k => $c) $o[] = [(string)$k, $c]; return $o; };
$json = json_encode([
  'site' => 'sebastiancakl.cz', 'tz' => 'Europe/Prague', 'at' => date('c'), 'ok' => is_writable($dir),
  'since' => $all ? $all[0]['d'] : null,
  'days' => array_slice($all, -$n),
  'top' => ['from' => $from, 'pages' => $top($pages), 'refs' => $top($refs), 'dev' => (object)$dev],
], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
$k = random_bytes(32); $iv = random_bytes(12); $tag = '';
$ct = openssl_encrypt($json, 'aes-256-gcm', $k, OPENSSL_RAW_DATA, $iv, $tag);
if ($ct === false || !openssl_public_encrypt($k, $ek, $PUB, OPENSSL_PKCS1_OAEP_PADDING)) { http_response_code(500); echo '{"err":"crypto"}'; exit; }
echo json_encode(['v' => 1, 'ek' => base64_encode($ek), 'iv' => base64_encode($iv), 'ct' => base64_encode($ct . $tag)]);

