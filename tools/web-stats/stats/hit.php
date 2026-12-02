<?php
// Měření návštěvnosti sebastiancakl.cz – bez cookies, bez externích služeb.
// Ukládá jen souhrnná čísla po dnech (zobrazení, návštěvníci, stránky, odkud lidé přišli, zařízení).
// Návštěvník = zkrácený hash z IP + prohlížeče s denně měněnou solí; sůl z předchozích dnů se maže, takže hashe nejdou zpětně spojit.
header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') { http_response_code(204); exit; }
$ua = substr($_SERVER['HTTP_USER_AGENT'] ?? '', 0, 300);
if ($ua === '' || preg_match('~bot|crawl|spider|slurp|preview|monitor|headless|lighthouse|pingdom|uptime|facebookexternalhit|curl|wget|python|java/|go-http|okhttp|axios~i', $ua)) { http_response_code(204); exit; }
$in = json_decode((string)file_get_contents('php://input', false, null, 0, 2048), true);
if (!is_array($in)) $in = [];
date_default_timezone_set('Europe/Prague');
$day = date('Y-m-d');
$dir = __DIR__ . '/data';
if (!is_dir($dir)) @mkdir($dir, 0700, true);
$sf = $dir . '/salt-' . $day . '.txt';
if (!is_file($sf)) {
  @file_put_contents($sf, bin2hex(random_bytes(16)), LOCK_EX);
  foreach ((array)glob($dir . '/salt-*.txt') as $o) if ($o !== $sf) @unlink($o);
}
$salt = (string)@file_get_contents($sf);
$ip = '';
foreach (['HTTP_X_FORWARDED_FOR', 'HTTP_X_REAL_IP', 'REMOTE_ADDR'] as $h) { if (!empty($_SERVER[$h])) { $ip = trim(explode(',', $_SERVER[$h])[0]); break; } }
$vid = substr(hash('sha256', $salt . '|' . $ip . '|' . $ua), 0, 16);
$path = parse_url((string)($in['p'] ?? '/'), PHP_URL_PATH);
$path = is_string($path) && $path !== '' ? $path : '/';
$path = preg_replace('~/index\.(html?|php)$~i', '/', $path);
$path = substr(preg_replace('#[^\w/.\-~%]#u', '', $path), 0, 100) ?: '/';
$ref = '';
if (!empty($in['r'])) {
  $h = strtolower((string)parse_url((string)$in['r'], PHP_URL_HOST));
  $h = preg_replace('~^(www|m|l|lm|mobile|out)\.~', '', $h);
  if ($h !== '' && !preg_match('~(^|\.)sebastiancakl\.cz$~', $h)) $ref = substr($h, 0, 60);
}
$src = strtolower(substr(preg_replace('~[^a-z0-9_.\-]~i', '', (string)($in['s'] ?? '')), 0, 40));
$w = (int)($in['w'] ?? 0);
$dev = $w > 0 && $w < 768 ? 'm' : ($w >= 768 && $w < 1100 ? 't' : 'd');
$f = $dir . '/' . $day . '.json';
$fp = @fopen($f, 'c+');
if (!$fp) { http_response_code(204); exit; }
flock($fp, LOCK_EX);
$d = json_decode((string)stream_get_contents($fp), true);
if (!is_array($d)) $d = ['d' => $day, 'pv' => 0, 'v' => [], 'pages' => [], 'refs' => [], 'dev' => []];
$d['pv'] = ($d['pv'] ?? 0) + 1;
$new = !isset($d['v'][$vid]);
$d['v'][$vid] = ($d['v'][$vid] ?? 0) + 1;
if (count($d['pages']) < 300 || isset($d['pages'][$path])) $d['pages'][$path] = ($d['pages'][$path] ?? 0) + 1;
if ($new) {
  $k = $src !== '' ? $src : ($ref !== '' ? $ref : '(přímo)');
  if (count($d['refs']) < 200 || isset($d['refs'][$k])) $d['refs'][$k] = ($d['refs'][$k] ?? 0) + 1;
  $d['dev'][$dev] = ($d['dev'][$dev] ?? 0) + 1;
}
ftruncate($fp, 0); rewind($fp);
fwrite($fp, json_encode($d, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES));
fflush($fp); flock($fp, LOCK_UN); fclose($fp);
http_response_code(204);
