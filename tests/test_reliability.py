"""Offline regressions. No production credentials, DNS, installations or containers."""
import copy
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
BOOT = tempfile.TemporaryDirectory()
os.environ.update(DB_PATH=str(Path(BOOT.name)/'boot.db'), ADMIN_PASSWORD='test-password-only',
                  PUSH_TOKEN='test-push-only', REPORT_TOKEN='test-report-only', COOKIE_SECURE='0')
import models
from app import app
import cloudflare
from db_tools import snapshot, validate


def node(name='host-Reality', key='reality-vision', port=443):
    return dict(name=name, source_key=key, type='reality', server='192.0.2.10', port=port,
                region='jp', params=dict(uuid='test-uuid', pbk='a'*43, sni='example.com'))


class BackendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        models.DB_PATH = str(Path(self.tmp.name)/'sub.db')
        models.init_db()
        import api.templates
        models.init_templates(api.templates.DEFAULTS, pool='personal')
        models.init_templates(api.templates.CORP_DEFAULTS, pool='corp')
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session['is_admin'] = True
        self.isp = patch('generators.isp_lookup.isp_short_cached', return_value='test')
        self.isp.start(); self.addCleanup(self.isp.stop)

    def push(self, nodes, source='host:sing-box', mode='snapshot'):
        return self.client.post('/api/nodes/push', json=dict(sync_version=1,source_id=source,mode=mode,nodes=nodes),
                                headers={'Authorization':'Bearer test-push-only'})

    def test_adoption_retains_identity_and_ui_fields(self):
        old=node(); old.update(note='keep',sort_order=7,enabled=False,real_ip='192.0.2.10')
        nid=models.create_node(old)
        token=models.create_token(node_filter=[nid])
        new=node(port=24443)
        self.assertEqual(self.push([new]).status_code,200)
        current=models.get_node(nid)
        self.assertEqual((current['port'],current['note'],current['sort_order'],current['enabled']),(24443,'keep',7,False))
        self.assertEqual(models.get_token(token)['node_filter'],[nid])
        new.update(name='changed-script-name',server='192.0.2.20',port=34443)
        self.assertEqual(self.push([new]).status_code,200)
        self.assertEqual(len(models.list_nodes()),1)
        self.assertEqual(models.get_node(nid)['name'],old['name'])

    def test_snapshot_disappearance_and_reappearance(self):
        a,b=node(),node('host-second','second',8443)
        self.push([a,b]); bid=models.list_nodes()[1]['id']
        self.push([a]); self.assertEqual(models.get_node(bid)['source_active'],0)
        self.assertEqual(len(models.list_nodes(only_enabled=True)),1)
        self.push([a,b]); self.assertEqual(models.get_node(bid)['source_active'],1)
        self.assertEqual(len(models.list_nodes()),2)

    def test_append_separate_source_and_merge(self):
        self.push([node()])
        self.push([node('host-add','add-1',24443)],source='host:sing-box-extra',mode='merge')
        self.push([node('host-add-2','add-2',24444)],source='host:sing-box-extra',mode='merge')
        self.push([node()])
        self.assertEqual(len(models.list_nodes(only_enabled=True)),3)

    def test_bad_batch_does_not_write_or_call_dns(self):
        self.push([node()]); bad=node('bad','bad',0)
        good=node(port=444);good.update(domain='node.example.com',ip='192.0.2.10')
        with patch.object(cloudflare,'upsert_a_record') as dns:
            self.assertEqual(self.push([good,bad]).status_code,400)
            dns.assert_not_called()
        self.assertEqual(models.list_nodes()[0]['port'],443)
        self.assertEqual(self.push([]).status_code,400)
        self.assertEqual(self.push([node(),node()]).status_code,400)

    def test_conflict_rolls_back_prior_item(self):
        self.push([node()])
        for port in [555,556]: models.create_node(node('ambiguous','unused',port))
        changed=node(port=444)
        self.assertEqual(self.push([changed,node('ambiguous','ambiguous',557)]).status_code,409)
        self.assertEqual(models.list_nodes()[0]['port'],443)

    def test_dns_failure_no_db_update(self):
        self.push([node()]); n=node();n.update(domain='node.example.com',ip='192.0.2.20')
        with patch.object(cloudflare,'enabled',return_value=True), patch.object(cloudflare,'upsert_a_record',side_effect=cloudflare.CFError('test')):
            self.assertEqual(self.push([n]).status_code,502)
        self.assertEqual(models.list_nodes()[0]['server'],'192.0.2.10')

    def test_shared_dns_preserved_single_and_bulk(self):
        ids=[]
        for port in [443,8443]:
            n=node(port=port);n['domain']='node.example.com';ids.append(models.create_node(n))
        with patch.object(cloudflare,'delete_a_record') as dns:
            self.assertEqual(self.client.delete('/api/admin/nodes/'+str(ids[0])).status_code,200)
            self.assertEqual(self.client.post('/api/admin/nodes/bulk-delete',json={'ids':[ids[1]]}).json['deleted'],1)
            dns.assert_not_called()

    def test_legacy_cleanup_is_safe_and_push_compatible(self):
        nid=models.create_node(node())
        headers={'Authorization':'Bearer test-push-only'}
        r=self.client.post('/api/nodes/cleanup',json={'name_prefix':'host-'},headers=headers)
        self.assertEqual(r.status_code,410);self.assertIsNotNone(models.get_node(nid))
        self.assertEqual(self.client.post('/api/nodes/push',json=[node()],headers=headers).status_code,200)
        self.assertEqual(len(models.list_nodes()),1)

    def test_templates_sanitized_on_migration_and_save_rejected(self):
        for target,content in [('loon','ca-p12 = secret\nca-passphrase = pw\n{{NODES}}'),('quanx','[mitm]\np12=secret\npassphrase=pw\n{{NODES}}')]:
            models.set_setting('template:'+target,content)
            self.assertNotIn('secret',models.get_template(target))
            models.init_db()
            self.assertNotIn('secret',models.get_setting('template:'+target))
            self.assertEqual(self.client.put('/api/admin/templates/'+target,json={'content':content}).status_code,400)
            self.assertEqual(self.client.post('/api/admin/templates/'+target+'/reset').status_code,200)
            self.assertNotIn('secret',models.get_template(target))

    def test_cross_process_template_freshness(self):
        models.set_template('clash','old')
        self.assertEqual(models.get_template('clash'),'old')
        env=dict(os.environ,DB_PATH=models.DB_PATH,PYTHONPATH=str(ROOT/'backend'))
        subprocess.run([sys.executable,'-c','import models;models.set_template("clash","new")'],env=env,check=True)
        self.assertEqual(models.get_template('clash'),'new')

    def test_two_workers_migrate_same_legacy_schema(self):
        with models.get_db() as c:
            c.execute("DROP INDEX idx_nodes_source")
            for col in ['source_id','source_key','source_active']:
                c.execute('ALTER TABLE nodes DROP COLUMN '+col)
        env=dict(os.environ,DB_PATH=models.DB_PATH,PYTHONPATH=str(ROOT/'backend'))
        processes=[subprocess.Popen([sys.executable,'-c','import models;models.init_db()'],env=env,stderr=subprocess.PIPE) for _ in range(2)]
        for proc in processes:
            _,err=proc.communicate(timeout=15)
            self.assertEqual(proc.returncode,0,err)

    def test_node_edit_retains_hidden_real_ip(self):
        n=node();n['real_ip']='192.0.2.10';nid=models.create_node(n)
        self.assertEqual(self.client.put('/api/admin/nodes/'+str(nid),json=models.get_node(nid)).status_code,200)
        with models.get_db() as c:
            self.assertEqual(c.execute('SELECT real_ip FROM nodes').fetchone()[0],'192.0.2.10')

    def test_expiry_clear_and_omission(self):
        token=models.create_token(expire_at='2030-01-01T00:00:00');t=models.get_token(token)
        self.client.put('/api/admin/tokens/'+str(t['id']),json={'label':'new'})
        self.assertEqual(models.get_token(token)['expire_at'],'2030-01-01T00:00:00')
        self.client.put('/api/admin/tokens/'+str(t['id']),json={'expire_at':None})
        self.assertIsNone(models.get_token(token)['expire_at'])

    def test_udp_probe_not_marked_dead(self):
        n=node();n.update(type='tuic',params={'uuid':'test','password':'test'});models.create_node(n)
        with patch('socket.create_connection') as connect:
            r=self.client.post('/api/admin/nodes/healthcheck',json={})
            self.assertIsNone(r.json['results'][0]['alive']);connect.assert_not_called()

    def test_export_contains_uncheckpointed_wal(self):
        writer=sqlite3.connect(models.DB_PATH)
        self.addCleanup(writer.close)
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute("INSERT INTO settings(key,value) VALUES ('wal-test','yes')");writer.commit()
        self.assertTrue(Path(models.DB_PATH+'-wal').stat().st_size>0)
        exported=self.client.get('/api/admin/backup/export')
        path=Path(self.tmp.name)/'export.db';path.write_bytes(exported.data);validate(path)
        with sqlite3.connect(path) as c:
            self.assertEqual(c.execute("SELECT value FROM settings WHERE key='wal-test'").fetchone()[0],'yes')

    def test_restore_upload_stages_without_mutating(self):
        models.create_node(node())
        exported=self.client.get('/api/admin/backup/export').data
        models.create_node(node('second','second',8443))
        r=self.client.post('/api/admin/backup/import',data={'file':(io.BytesIO(exported),'old.db')})
        self.assertEqual(r.status_code,202);self.assertTrue(r.json['staged'])
        self.assertEqual(len(models.list_nodes()),2)
        validate(Path(self.tmp.name)/r.json['filename'])
        r=self.client.post('/api/admin/backup/import',data={'file':(io.BytesIO(b'broken'),'bad.db')})
        self.assertEqual(r.status_code,400);self.assertEqual(len(models.list_nodes()),2)

    def test_subscription_targets_and_token_boundaries(self):
        models.create_node(node());token=models.create_token(region_filter=['jp'])
        for target in ['clash','clash-classic','stash','clash-nodes','v2ray','shadowrocket','shadowrocket-conf','loon','quanx']:
            r=self.client.get(f'/sub/{token}?target={target}')
            self.assertEqual(r.status_code,200,target);self.assertTrue(r.data)
        self.assertEqual(self.client.get('/api/health').status_code,200)
        models.set_token_enabled(models.get_token(token)['id'],False)
        self.assertEqual(self.client.get('/sub/'+token).status_code,404)



    def test_p0_clean_templates_and_node_filter(self):
        import api.templates as tpl_mod
        banned = ('haijiao', 'lsp.conf', 'JD_DailyBonus', 'usbeibao', 'SoftwareUpdate.sgmodule', 'BoxJs')
        for target, content in tpl_mod.DEFAULTS.items():
            for word in banned:
                self.assertNotIn(word, content, f'{target} 仍残留私人或灰产规则: {word}')
        # 验证快照不残留 -wal/-shm
        snap_file = Path(self.tmp.name) / 'check_clean.db'
        snapshot(models.DB_PATH, snap_file)
        self.assertFalse(Path(str(snap_file) + '-wal').exists())
        self.assertFalse(Path(str(snap_file) + '-shm').exists())
        # 验证 Token node_filter 更新与订阅过滤闭环
        n1 = models.create_node(node('n1', 'k1', 443))
        n2 = models.create_node(node('n2', 'k2', 8443))
        tok_str = models.create_token(label='friend', node_filter=[n1, n2])
        tok = models.get_token(tok_str)
        self.assertEqual(self.client.put(f"/api/admin/tokens/{tok['id']}", json={'node_filter': [n2]}).status_code, 200)
        self.assertEqual(models.get_token(tok_str)['node_filter'], [n2])
        sub_txt = self.client.get(f'/sub/{tok_str}?target=clash').data.decode()
        self.assertIn('port: 8443', sub_txt)
        self.assertNotIn('port: 443', sub_txt)



    def test_p1_guide_page_ext_routes_and_token_rotate(self):
        models.create_node(node('jp-1', 'k1', 443))
        tok_str = models.create_token(label='国内朋友A', region_filter=['jp'])
        # 1. 显式访问 /guide 返回 HTML 且不增加 access_count
        r_guide = self.client.get(f'/sub/{tok_str}/guide')
        self.assertEqual(r_guide.status_code, 200)
        self.assertIn('text/html', r_guide.content_type)
        self.assertIn('国内朋友A', r_guide.data.decode())
        self.assertEqual(models.get_token(tok_str)['access_count'], 0)
        # 2. 纯浏览器访问 /sub/<token> 自动展示引导页且不计入客户端拉取
        browser_hdr = {'Accept': 'text/html,application/xhtml+xml', 'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1'}
        r_auto = self.client.get(f'/sub/{tok_str}', headers=browser_hdr)
        self.assertEqual(r_auto.status_code, 200)
        self.assertIn('Shadowrocket', r_auto.data.decode())
        self.assertEqual(models.get_token(tok_str)['access_count'], 0)
        # 3. 代理客户端哪怕带 text/html 或访问后缀路由，必须拿到纯配置且正常计数
        clash_hdr = {'Accept': 'text/html,*/*', 'User-Agent': 'ClashVerge/2.0 Mozilla/5.0'}
        r_clash = self.client.get(f'/sub/{tok_str}', headers=clash_hdr)
        self.assertIn('proxies:', r_clash.data.decode())
        self.assertEqual(models.get_token(tok_str)['access_count'], 1)
        for ext in ('clash.yaml', 'stash.yaml', 'loon.lcf', 'quanx.conf', 'shadowrocket.conf', 'nodes.txt'):
            rext = self.client.get(f'/sub/{tok_str}/{ext}')
            self.assertEqual(rext.status_code, 200, ext)
            self.assertIn('text/plain', rext.content_type)
        # 4. Token 轮换后旧链接立刻 404，新链接保留筛选条件且计数清零
        tok_obj = models.get_token(tok_str)
        rot = self.client.post(f"/api/admin/tokens/{tok_obj['id']}/rotate")
        self.assertEqual(rot.status_code, 200)
        new_str = rot.json['token']
        self.assertNotEqual(new_str, tok_str)
        self.assertEqual(self.client.get(f'/sub/{tok_str}').status_code, 404)
        self.assertEqual(self.client.get(f'/sub/{tok_str}/guide').status_code, 404)
        self.assertEqual(self.client.get(f'/sub/{new_str}/guide').status_code, 200)
        new_obj = models.get_token(new_str)
        self.assertEqual((new_obj['label'], new_obj['region_filter'], new_obj['access_count']), ('国内朋友A', ['jp'], 0))



    def test_p2_template_sandbox_rollback_and_sync_logs(self):
        # 1. 沙盒校验：拦截坏 YAML 缩进或指向不存在策略组的 Clash 模板
        orig_clash = models.get_template('clash')
        bad_yaml = "proxies:\n  {{PROXIES}}\nproxy-groups: [unclosed"
        self.assertEqual(self.client.put('/api/admin/templates/clash', json={'content': bad_yaml}).status_code, 400)
        dangling_group = "proxies:\n  {{PROXIES}}\nproxy-groups:\n  - name: A\n    type: select\n    proxies: [NON_EXISTENT_GROUP]\nrules:\n  - MATCH,A\n"
        r_dangling = self.client.put('/api/admin/templates/clash', json={'content': dangling_group})
        self.assertEqual(r_dangling.status_code, 400)
        self.assertIn('NON_EXISTENT_GROUP', r_dangling.json['error'])
        self.assertEqual(models.get_template('clash'), orig_clash)

        # 2. 合法修改自动记录历史，并支持一键回滚
        valid_clash = "proxies:\n  {{PROXIES}}\nproxy-groups:\n  - name: Proxy\n    type: select\n    proxies: [DIRECT]\nrules:\n  - MATCH,Proxy\n"
        r_ok = self.client.put('/api/admin/templates/clash', json={'content': valid_clash, 'note': '精简测试版'})
        self.assertEqual(r_ok.status_code, 200)
        hist = r_ok.json['history']
        self.assertEqual(len(hist), 1)
        hid = hist[0]['id']
        self.assertEqual(self.client.get(f'/api/admin/templates/clash/history/{hid}').json['content'], orig_clash)
        r_rb = self.client.post(f'/api/admin/templates/clash/rollback/{hid}')
        self.assertEqual(r_rb.status_code, 200)
        self.assertEqual(models.get_template('clash'), orig_clash)

        # 3. 节点推送审计日志与已知 ISP 缓存复用、sort_order 排序
        self.assertEqual(self.push([node('n-a', 'ka', 443), node('n-b', 'kb', 8443)], source='tokyo-1:sing-box').status_code, 200)
        self.assertEqual(self.push([node('n-a', 'ka', 443)], source='tokyo-1:sing-box').status_code, 200)
        logs = self.client.get('/api/admin/sync-logs').json['logs']
        self.assertGreaterEqual(len(logs), 2)
        self.assertEqual((logs[0]['source_id'], logs[0]['total_count'], logs[0]['deactivated']), ('tokyo-1:sing-box', 1, 1))
        # 验证 sort_order 排序生效
        nodes_all = models.list_nodes()
        n_second = nodes_all[1]
        n_second['sort_order'] = -10
        self.assertEqual(self.client.put(f"/api/admin/nodes/{n_second['id']}", json=n_second).status_code, 200)
        self.assertEqual(models.list_nodes()[0]['id'], n_second['id'])



    def test_p3_singbox_target_and_script_pin(self):
        # 写入四协议节点，验证 sing-box JSON 输出完整包含全部 4 种协议及分组路由
        models.create_node(node('jp-r', 'kr', 443))
        models.create_node(dict(name='jp-hy2', source_key='kh', type='hysteria2', server='192.0.2.10', port=30001, region='jp', params=dict(password='pw', sni='jp.example.com', insecure=False)))
        models.create_node(dict(name='jp-tuic', source_key='kt', type='tuic', server='192.0.2.10', port=40001, region='jp', params=dict(uuid='u1', password='pw', sni='jp.example.com', insecure=False)))
        models.create_node(dict(name='jp-ss', source_key='ks', type='shadowsocks', server='192.0.2.10', port=20001, region='jp', params=dict(method='chacha20-ietf-poly1305', password='pw')))
        tok_str = models.create_token(label='sb-user', region_filter=['jp'])

        # 1. ?target=singbox 与 /singbox.json 与 SFA UA 自动识别
        for path, hdr in (
            (f'/sub/{tok_str}?target=singbox', {}),
            (f'/sub/{tok_str}/singbox.json', {}),
            (f'/sub/{tok_str}', {'User-Agent': 'SFA/1.13.0 (Android; sing-box 1.13.0)'}),
        ):
            r = self.client.get(path, headers=hdr)
            self.assertEqual(r.status_code, 200, path)
            cfg = json.loads(r.data.decode())
            types = {o['type'] for o in cfg['outbounds']}
            self.assertTrue({'vless', 'hysteria2', 'tuic', 'shadowsocks', 'selector', 'urltest', 'direct'} <= types)
            self.assertEqual(cfg['route']['final'], '🚀 节点选择')

        # 2. 交付页包含 sing-box:// 一键导入协议，reality.sh 默认锁定版本且语法合法
        guide_html = self.client.get(f'/sub/{tok_str}/guide').data.decode()
        self.assertIn('sing-box://import-remote-profile', guide_html)
        reality_sh = (ROOT / 'reality.sh').read_text()
        self.assertIn('SINGBOX_VERSION:-v1.13.13', reality_sh)
        self.assertIn('install -m 755', reality_sh)



    def test_p4_single_minor_region_and_manual_group(self):
        from generators import node_validator
        models.create_node(dict(name='de-node', source_key='kde', type='reality', server='192.0.2.55', port=443, region='de', params=dict(uuid='u1', pbk='a'*43, sni='example.com')))
        models.create_node(dict(name='it-node', source_key='kit', type='reality', server='192.0.2.56', port=443, region='other', params=dict(uuid='u2', pbk='a'*43, sni='example.com')))
        tok_de = models.create_token(label='iris', region_filter=['de'])
        for tgt in ('clash', 'clash-classic', 'stash', 'loon', 'quanx', 'singbox'):
            r = self.client.get(f'/sub/{tok_de}?target={tgt}')
            self.assertEqual(r.status_code, 200, tgt)
            body = r.data.decode()
            self.assertIn('德国', body, f'{tgt} 未包含德国节点或分组')
            if tgt in ('clash', 'clash-classic', 'stash'):
                self.assertEqual(node_validator.check_clash_config(body), [], tgt)



    def test_p5_cinema_glass_ui_and_mobile_rules(self):
        fe = (ROOT / 'frontend/index.html').read_text(encoding='utf-8')
        st = (ROOT / 'backend/static/index.html').read_text(encoding='utf-8')
        self.assertEqual(fe, st)
        # 验证首帧主题锁、4 套主题色、iOS 16px 防缩放、安全区避让与零 hide-sm 阉割
        for marker in ('id="sm-early-theme"', 'data-accent="ocean"', 'font-size: 16px', 'safe-area-inset-bottom'):
            self.assertIn(marker, fe)
        self.assertNotIn('hide-sm', fe)
        self.assertIn('cycleAccent', fe)
        self.assertNotIn('palette-bar', fe)
        # 验证首页 HTTP 200 正常下发新版静态页
        with self.client.get('/') as r:
            self.assertEqual(r.status_code, 200)
            self.assertIn('星枢', r.data.decode())
            self.assertEqual(r.headers.get('Cache-Control'), 'no-cache')
        for lock_kw in ('[v-cloak]', 'id="app" v-cloak', 'sm_authed', '!isAdmin && !authChecking'):
            self.assertIn(lock_kw, fe)



    def test_p6_bootstrap_cache_gzip_and_dynamic_favicon(self):
        models.create_node(node('fast-jp', 'kfast', 443))
        models.create_token(label='fast-tok', region_filter=['jp'])
        # 1. 已登录态 /api/bootstrap 一次返回全部首屏数据，且支持 gzip
        r_boot = self.client.get('/api/bootstrap', headers={'Accept-Encoding': 'gzip'})
        self.assertEqual(r_boot.status_code, 200)
        import gzip as _gz
        raw = _gz.decompress(r_boot.data) if r_boot.headers.get('Content-Encoding') == 'gzip' else r_boot.data
        payload = json.loads(raw.decode())
        self.assertTrue(payload['is_admin'])
        self.assertEqual(len(payload['nodes']), 1)
        self.assertEqual(len(payload['tokens']), 1)
        self.assertTrue(payload['push_token'])

        # 2. 未登录态 /api/bootstrap 严禁泄露节点或 Token
        anon = app.test_client()
        r_anon = anon.get('/api/bootstrap')
        self.assertEqual(r_anon.json, {'is_admin': False})

        # 3. /vendor/* 静态资源必须带 immutable 强缓存头
        with self.client.get('/vendor/qrcode.js') as r_vendor:
            self.assertEqual(r_vendor.status_code, 200)
            self.assertIn('immutable', r_vendor.headers.get('Cache-Control', ''))

        # 4. 前端包含动态 Canvas Favicon 引擎与单次 bootstrap 调用
        fe = (ROOT / 'frontend/index.html').read_text(encoding='utf-8')
        self.assertIn('window.__syncFavicon', fe)
        self.assertIn("this.api('/api/bootstrap')", fe)



    def test_p7_init_ipv6_dns_online_mode(self):
        import os, stat, tempfile
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            bin_dir = td_p / 'bin'
            bin_dir.mkdir()

            def write_mock(name, body):
                p = bin_dir / name
                p.write_text('#!/bin/bash\n' + body + '\n', encoding='utf-8')
                p.chmod(p.stat().st_mode | stat.S_IEXEC)

            write_mock('chattr', 'exit 0')
            write_mock('dig', 'echo 2606:4700::6810:84e5')

            # 场景1: 双栈机器 + SmartDNS 运行中 -> 自动补齐 [::1]:53 与 IPv6 上游
            write_mock('ip', 'if [[ "$1" == "-6" ]]; then echo "inet6 2001:db8::1/64 scope global"; else echo "inet 198.51.100.2/24 scope global"; fi')
            write_mock('systemctl', 'exit 0')
            resolv = td_p / 'resolv.conf'
            smart = td_p / 'smartdns.conf'
            resolv.write_text('nameserver 127.0.0.1\n', encoding='utf-8')
            smart.write_text('bind 127.0.0.1:53\nserver-https https://1.1.1.1/dns-query\n', encoding='utf-8')

            env = {
                **os.environ,
                'PATH': f"{bin_dir}:{os.environ.get('PATH', '')}",
                'SM_SKIP_ROOT': '1',
                'RESOLV_CONF': str(resolv),
                'SMARTDNS_CONF': str(smart),
            }
            r1 = subprocess.run(['bash', str(ROOT / 'init.sh'), '--ipv6-dns'], env=env, capture_output=True, text=True)
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertIn('bind [::1]:53', smart.read_text(encoding='utf-8'))
            self.assertIn('2606:4700:4700::1111', smart.read_text(encoding='utf-8'))
            self.assertEqual(
                resolv.read_text(encoding='utf-8').strip().splitlines(),
                ['nameserver 127.0.0.1', 'nameserver ::1', 'nameserver 2606:4700:4700::1111'],
            )

            # 场景2: 纯 IPv6 机器 + 未装 SmartDNS -> 严格写入 3 条纯 IPv6 nameserver
            write_mock('ip', 'if [[ "$1" == "-6" ]]; then echo "inet6 2001:db8::1/64 scope global"; else exit 0; fi')
            write_mock('systemctl', 'exit 1')
            r2 = subprocess.run(['bash', str(ROOT / 'init.sh'), '--ipv6-dns'], env=env, capture_output=True, text=True)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(
                resolv.read_text(encoding='utf-8').strip().splitlines(),
                ['nameserver 2606:4700:4700::1111', 'nameserver 2001:4860:4860::8888', 'nameserver 2606:4700:4700::1001'],
            )



    def test_p8_corp_pool_isolation_xhs_and_agent_quota(self):
        from generators import node_validator
        # 1. 物理隔离校验: 个人池节点(jp) 与 企业池节点(us, hk, multi_user=True)
        models.create_node(dict(name='my-dmit-jp', type='reality', server='198.51.100.10', port=443,
                                region='jp', pool='personal', params=dict(uuid='personal-shared-uuid', pbk='a'*43, sni='apple.com')))
        models.create_node(dict(name='corp-sjc-1', type='reality', server='198.51.100.20', port=28513,
                                region='us', pool='corp', multi_user=True, params=dict(uuid='node-default-uuid', pbk='b'*43, sni='gateway.icloud.com')))
        models.create_node(dict(name='corp-hk-1', type='reality', server='198.51.100.30', port=443,
                                region='hk', pool='corp', multi_user=True, params=dict(uuid='node-hk-uuid', pbk='c'*43, sni='gateway.icloud.com')))

        tok_personal = models.create_token(label='frank-self', pool='personal')
        r_batch = self.client.post('/api/admin/corp/tokens/batch', json={
            'text': '张三,海外运营,5,us\n李四,技术研发,10,it'
        })
        self.assertEqual(r_batch.status_code, 201)
        self.assertEqual(r_batch.json['created_count'], 2)
        u1, u2 = r_batch.json['tokens'][0], r_batch.json['tokens'][1]
        self.assertNotEqual(u1['client_uuid'], u2['client_uuid'])

        # 个人 Token 绝不会看到企业节点；企业员工绝不会看到个人 DMIT 节点，且各自注入专属 UUID
        sub_p = self.client.get(f"/sub/{tok_personal}?target=clash").data.decode()
        self.assertIn('198.51.100.10', sub_p)
        self.assertNotIn('198.51.100.20', sub_p)

        sub_u1 = self.client.get(f"/sub/{u1['token']}/clash.yaml").data.decode()
        sub_u2 = self.client.get(f"/sub/{u2['token']}/clash.yaml").data.decode()
        self.assertNotIn('198.51.100.10', sub_u1)
        self.assertIn(u1['client_uuid'], sub_u1)
        self.assertNotIn(u2['client_uuid'], sub_u1)
        self.assertIn(u2['client_uuid'], sub_u2)

        # 2. 企业 Clash 模板结构校验: 尚未添加意大利/英国节点时自动裁剪空组，0 悬空报错，且小红书绝不含香港/DIRECT
        self.assertEqual(node_validator.check_clash_config(sub_u1), [])
        self.assertIn('📕 小红书运营', sub_u1)
        self.assertNotIn('🇮🇹 意大利', sub_u1)
        import yaml as _yaml
        parsed_u1 = _yaml.safe_load(sub_u1)
        xhs_grp = next(g for g in parsed_u1['proxy-groups'] if g['name'] == '📕 小红书运营')
        self.assertEqual(xhs_grp['proxies'], ['🇺🇸 美国'])

        # 动态新增一台意大利企业节点后，「🇮🇹 意大利」自动点亮，且李四(首选 it)自动把意大利置顶
        models.create_node(dict(name='corp-milan-1', type='reality', server='198.51.100.40', port=443,
                                region='it', pool='corp', multi_user=True, params=dict(uuid='node-it', pbk='d'*43, sni='gateway.icloud.com')))
        sub_u2_it = self.client.get(f"/sub/{u2['token']}/clash.yaml").data.decode()
        self.assertEqual(node_validator.check_clash_config(sub_u2_it), [])
        xhs_grp_u2 = next(g for g in _yaml.safe_load(sub_u2_it)['proxy-groups'] if g['name'] == '📕 小红书运营')
        self.assertEqual(xhs_grp_u2['proxies'][0], '🇮🇹 意大利')

        # 3. Agent 同步与单日流量超标自动软限速 (张三配额 5GB，上报 6GB 后仅张三被标记限速，李四不受影响)
        hdr = {'Authorization': 'Bearer test-push-only'}
        cfg0 = self.client.get('/api/agent/config', headers=hdr).json
        self.assertEqual(len(cfg0['users']), 2)
        self.assertFalse(any(u['throttled'] for u in cfg0['users']))

        rep = self.client.post('/api/agent/report', headers=hdr, json={
            'source_id': 'corp-sjc-1:xray-new',
            'host': 'corp-sjc-1',
            'version': '3.0',
            'synced_users': 2,
            'stats': [
                {'token_id': u1['id'], 'up': 1 * (1024 ** 3), 'down': 5 * (1024 ** 3)},
                {'token_id': u2['id'], 'up': 100 * (1024 ** 2), 'down': 200 * (1024 ** 2)},
            ],
        })
        self.assertEqual(rep.status_code, 200)
        self.assertIn(str(u1['id']), {str(k) for k in rep.json['throttled'].keys()})
        self.assertNotIn(str(u2['id']), {str(k) for k in rep.json['throttled'].keys()})

        # 客户端 Subscription-Userinfo 实时反映今日已用字节与日配额；CSV 导出正常包含员工信息
        r_sub_hdr = self.client.get(f"/sub/{u1['token']}?target=v2ray")
        self.assertIn(f"download={5 * (1024 ** 3)}", r_sub_hdr.headers.get('Subscription-Userinfo', ''))
        r_csv = self.client.get('/api/admin/corp/tokens/export.csv')
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn('张三', r_csv.data.decode('utf-8-sig'))

        # 离职员工一键禁用后，订阅立即 404 且从 Agent 名单中秒剔除
        self.client.post(f"/api/admin/tokens/{u1['id']}/toggle", json={'enabled': False})
        self.assertEqual(self.client.get(f"/sub/{u1['token']}/clash.yaml").status_code, 404)
        cfg1 = self.client.get('/api/agent/config', headers=hdr).json
        self.assertEqual([u['token_id'] for u in cfg1['users']], [u2['id']])



    def test_p9_corp_guide_seafile_downloads_and_dual_pool_ui(self):
        # 1. 配置 Seafile 下载链接与提取码、企业专属订阅域名与小红书提示
        r_pol = self.client.put('/api/admin/corp/policy', json={
            'corp_sub_base_url': 'https://sub-corp.example.com',
            'default_daily_quota_gb': 8,
            'default_throttle_rate': '3mbps',
            'downloads': {
                'windows': [{'name': 'Clash Verge Rev', 'version': 'v2.2.3', 'url': 'https://seafile.example.com/f/win64/', 'code': 'a8k2m9', 'note': 'Win10/11安装包', 'recommended': True}],
                'macos': [{'name': 'Shadowrocket Mac', 'version': '2.2', 'url': 'https://seafile.example.com/f/mac/', 'code': '', 'note': 'M系列芯片直接用', 'recommended': True}],
                'android': [{'name': 'FlClash Android', 'version': '0.8', 'url': 'https://seafile.example.com/f/apk/', 'code': 'apk666', 'note': '安卓安装包', 'recommended': True}],
                'ios': [],
            },
        })
        self.assertEqual(r_pol.status_code, 200)

        models.create_node(dict(name='corp-la-1', type='reality', server='198.51.100.88', port=28513,
                                region='us', pool='corp', multi_user=True, params=dict(uuid='u-la', pbk='b'*43, sni='gateway.icloud.com')))
        tok_corp = models.create_token(label='王敏', pool='corp', dept='小红书美区组')

        # 2. 企业交付页必须包含 Seafile 下载地址、提取码、企业专属域名、Mac 小火箭专栏及 v2ray 防穿帮警告
        guide_corp = self.client.get(f'/sub/{tok_corp}/guide').data.decode()
        for kw in ('https://seafile.example.com/f/win64/', 'a8k2m9', 'https://sub-corp.example.com/sub/',
                   '小红书美区组', 'srMacStep1', 'srMacStep2', 'geosite:xiaohongshu', '"quotaGb": 8.0', ' GB 高速配额'):
            self.assertIn(kw, guide_corp)

        # 3. 个人空间交付页不受企业 Seafile 配置污染，且前端包含双空间切换器
        tok_pers = models.create_token(label='个人好友', pool='personal')
        guide_pers = self.client.get(f'/sub/{tok_pers}/guide').data.decode()
        self.assertNotIn('seafile.example.com', guide_pers)

        fe = (ROOT / 'frontend/index.html').read_text(encoding='utf-8')
        for ui_kw in ('switchPool', 'openCorpPolicy', 'openBatchModal', 'openCorpTraffic', "it:'🇮🇹'"):
            self.assertIn(ui_kw, fe)



    def test_p10_sub_agent_config_transform_and_shaper_rate(self):
        sys.path.insert(0, str(ROOT))
        import sub_agent

        # 1. 构造 corp-sjc-1 xray-new 真实配置骨架 (含 127.0.0.1/32 -> blackhole 与 googlevideo.com -> direct)
        sjc_doc = {
            "inbounds": [
                {
                    "port": 28513, "protocol": "vless", "tag": "VLESSReality",
                    "settings": {"clients": [{"id": "legacy-static-uuid", "flow": "xtls-rprx-vision"}], "decryption": "none"},
                    "streamSettings": {"network": "tcp", "security": "reality",
                                       "realitySettings": {"publicKey": "b"*43, "serverNames": ["gateway.icloud.com"], "shortIds": [""]}},
                }
            ],
            "outbounds": [
                {"tag": "direct", "protocol": "freedom", "settings": {"domainStrategy": "UseIPv4"}},
                {"tag": "blackhole", "protocol": "blackhole", "settings": {}},
            ],
            "routing": {
                "rules": [
                    {"type": "field", "protocol": ["bittorrent"], "outboundTag": "blackhole"},
                    {"type": "field", "ip": ["127.0.0.1/32", "10.0.0.0/8"], "outboundTag": "blackhole"},
                    {"type": "field", "domain": ["google.com", "googlevideo.com", "youtube.com"], "outboundTag": "direct"},
                    {"type": "field", "network": "udp,tcp", "outboundTag": "direct"},
                ]
            },
        }
        users = [
            {"token_id": 11, "email": "u11@corp.sub", "uuid": "uuid-emp-11", "password": "pw11", "throttled": True, "throttle_rate": "2mbps"},
            {"token_id": 12, "email": "u12@corp.sub", "uuid": "uuid-emp-12", "password": "pw12", "throttled": False, "throttle_rate": "2mbps"},
        ]

        # 节点提取检查
        extracted = sub_agent.extract_corp_nodes(sjc_doc, "198.51.100.20", "corp-sjc-1", "us")
        self.assertEqual(len(extracted), 1)
        self.assertTrue(extracted[0]["multi_user"])
        self.assertEqual(extracted[0]["pool"], "corp")

        # 转换检查: sm-api-in 必须在 rules[0] (早于 127.0.0.1/32 blackhole)；限速规则必须早于 googlevideo.com -> direct
        cand = sub_agent.transform_xray_config(sjc_doc, users, {"block_bt": True, "block_smtp": True}, keep_static_clients=True)
        clients = cand["inbounds"][0]["settings"]["clients"]
        self.assertEqual([c["id"] for c in clients], ["legacy-static-uuid", "uuid-emp-11", "uuid-emp-12"])
        rules = cand["routing"]["rules"]
        self.assertEqual(rules[0]["inboundTag"], ["sm-api-in"])
        idx_thr = next(i for i, r in enumerate(rules) if r.get("outboundTag") == "sm-thr-11")
        idx_ytb = next(i for i, r in enumerate(rules) if "googlevideo.com" in (r.get("domain") or []))
        idx_ssrf = next(i for i, r in enumerate(rules) if "127.0.0.1/32" in (r.get("ip") or []))
        self.assertGreater(idx_thr, idx_ssrf)
        self.assertLess(idx_thr, idx_ytb)

        # 关闭 keep_static_clients 后旧共享密钥被剔除；strip_agent_artifacts 可 100% 还原原配置
        strict_cand = sub_agent.transform_xray_config(cand, users, {"block_bt": True, "block_smtp": True}, keep_static_clients=False)
        self.assertEqual([c["id"] for c in strict_cand["inbounds"][0]["settings"]["clients"]], ["uuid-emp-11", "uuid-emp-12"])
        restored = sub_agent.strip_agent_artifacts(cand)
        self.assertEqual(sub_agent.canonical_hash(restored), sub_agent.canonical_hash(sjc_doc))

        # 2. 真实回环异步令牌桶多并发流控自检
        sub_agent.run_selftest()



    def test_p11_server_monthly_billing_cycle_calibration_and_nic_delta(self):
        sys.path.insert(0, str(ROOT))
        import sub_agent

        # 1. 跨月与月底 31 号小月自动对齐周期算法测试
        self.assertEqual(models.compute_billing_window("2026-12-10", 15), ("2026-11-15", "2026-12-15", 5))
        self.assertEqual(models.compute_billing_window("2026-12-15", 15), ("2026-12-15", "2027-01-15", 31))
        self.assertEqual(models.compute_billing_window("2026-03-01", 31), ("2026-02-28", "2026-03-31", 30))

        # 2. sub_agent 物理网卡 /proc/net/dev 增量采样测试 (首轮基线0增量 + 正常累加 + 重启归零防负数)
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            p_route = td_p / "route"
            p_dev = td_p / "dev"
            st_file = td_p / "nic_state.json"
            p_route.write_text("Iface\tDestination\tGateway\tFlags\nens18\t00000000\t010011AC\t0003\n", encoding="utf-8")
            p_dev.write_text(
                "Inter-|   Receive                                                |  Transmit\n"
                " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
                "  ens18: 500000000 100 0 0 0 0 0 0 800000000 100 0 0 0 0 0 0\n",
                encoding="utf-8",
            )
            tracker = sub_agent.NicDeltaTracker(st_file, proc_route=p_route, proc_dev=p_dev)
            # 首次采样只建立基线，不把历史 1.3GB 灌入今日
            d0 = tracker.sample_delta()
            self.assertEqual(d0, {"iface": "ens18", "rx": 0, "tx": 0})
            # 网卡收发各涨 100MB / 200MB
            p_dev.write_text(
                "H1\nH2\n  ens18: 604857600 200 0 0 0 0 0 0 1009715200 200 0 0 0 0 0 0\n",
                encoding="utf-8",
            )
            d1 = tracker.sample_delta()
            self.assertEqual(d1, {"iface": "ens18", "rx": 104857600, "tx": 209715200})
            # 模拟服务器重启后 /proc/net/dev 归零并新跑了 50MB
            p_dev.write_text(
                "H1\nH2\n  ens18: 52428800 50 0 0 0 0 0 0 52428800 50 0 0 0 0 0 0\n",
                encoding="utf-8",
            )
            d2 = tracker.sample_delta()
            self.assertEqual(d2, {"iface": "ens18", "rx": 52428800, "tx": 52428800})

        # 3. 面板机房账单配置、中途校准、计费方向切换与早报预警联动
        hdr = {"Authorization": "Bearer test-push-only"}
        r_cfg = self.client.put("/api/admin/servers/billing/corp-sjc-1", json={
            "label": "圣何塞1号",
            "pool": "corp",
            "billing_day": 15,
            "monthly_quota_gb": 1000,
            "billing_mode": "both",
            "warn_pct": 80,
            "sync_used_gb": 810,  # 校准机房后台当前已跑 810 GB -> 超过 80% 触发预警
        })
        self.assertEqual(r_cfg.status_code, 200)
        srv = r_cfg.json["server"]
        self.assertEqual(srv["status"], "warn")
        self.assertAlmostEqual(srv["usage_pct"], 81.0, places=1)

        # Agent 上报网卡新增 rx=4GB, tx=6GB (双向合计 +10GB -> 820GB)
        GiB = 1024 ** 3
        self.client.post("/api/agent/report", headers=hdr, json={
            "source_id": "corp-sjc-1:xray-new",
            "host": "corp-sjc-1",
            "pool": "corp",
            "version": "3.1",
            "nic": {"iface": "ens18", "rx": 4 * GiB, "tx": 6 * GiB},
            "stats": [],
        })
        s_after = self.client.get("/api/admin/servers/billing?pool=corp").json["servers"][0]
        self.assertEqual(s_after["nic_name"], "ens18")
        self.assertAlmostEqual(s_after["used_bytes"] / GiB, 820.0, places=1)

        # 验证 /api/report 早报接口包含机房流量预警提示
        rep_daily = self.client.get("/api/report", headers={"Authorization": "Bearer test-report-only"}).json
        self.assertIn("机房流量预警", rep_daily["summary"])
        self.assertEqual(len(rep_daily["servers"]["warnings"]), 1)



    def test_p12_l7_domain_ip_blacklist_whitelist_cn_return_and_xudp(self):
        sys.path.insert(0, str(ROOT))
        import sub_agent

        # 1. 非法 IP/CIDR 保存时必须 400 拦截，防污染节点 Xray 配置
        r_bad = self.client.put('/api/admin/corp/policy', json={'custom_block_ips': ['999.999.1.1']})
        self.assertEqual(r_bad.status_code, 400)

        # 2. 保存完整 L7 黑白名单 + 开启防大陆回国流量 + 目标 IP 黑名单 (替代旧 QoS deny_ips)
        r_ok = self.client.put('/api/admin/corp/policy', json={
            'block_speedtest': True,
            'block_os_updates': True,
            'block_porn': True,
            'block_cn_return': True,
            'custom_block_domains': 'douyin.com\n*.bad.example.com\ncategory-ads-all',
            'custom_block_ips': '98.98.70.69\n198.51.100.0/24',
            'custom_allow_domains': 'vip.bad.example.com',
        })
        self.assertEqual(r_ok.status_code, 200, r_ok.data)

        ag_cfg = self.client.get('/api/agent/config', headers={'Authorization': 'Bearer test-push-only'}).json
        l7 = ag_cfg['l7_rules']
        # 普通域名必须编译为 O(1) domain: 后缀而非低效 regexp；防回国自动豁免小红书
        self.assertIn('domain:douyin.com', l7['block_domains'])
        self.assertIn('domain:bad.example.com', l7['block_domains'])
        self.assertIn('geosite:category-ads-all', l7['block_domains'])
        self.assertIn('domain:speedtest.net', l7['block_domains'])
        self.assertIn('geosite:cn', l7['block_domains'])
        self.assertIn('domain:xiaohongshu.com', l7['allow_domains'])
        self.assertIn('domain:vip.bad.example.com', l7['allow_domains'])
        self.assertIn('98.98.70.69/32', l7['hard_block_ips'])
        self.assertEqual(l7['cn_return_ips'], ['geoip:cn'])

        # 3. 校验 Xray 5 层防绕过路由顺序 + 100% 无损卸载哈希一致性
        sjc_doc = {
            'inbounds': [{'port': 28513, 'protocol': 'vless', 'tag': 'VLESSReality',
                          'settings': {'clients': [{'id': 'static-u', 'flow': 'xtls-rprx-vision'}], 'decryption': 'none'},
                          'streamSettings': {'network': 'tcp', 'security': 'reality',
                                             'realitySettings': {'publicKey': 'b'*43, 'serverNames': ['gateway.icloud.com'], 'shortIds': ['']}}}],
            'outbounds': [{'tag': 'direct', 'protocol': 'freedom', 'settings': {}},
                          {'tag': 'blackhole', 'protocol': 'blackhole', 'settings': {}}],
            'routing': {'rules': [
                {'type': 'field', 'ip': ['127.0.0.1/32'], 'outboundTag': 'blackhole'},
                {'type': 'field', 'network': 'udp,tcp', 'outboundTag': 'direct'},
            ]},
        }
        users = [{'token_id': 11, 'email': 'u11@corp.sub', 'uuid': 'u-11', 'password': 'p11', 'throttled': True, 'throttle_rate': '2mbps'}]
        cand = sub_agent.transform_xray_config(sjc_doc, users, ag_cfg['l7_block'], l7_rules=l7)
        rtags = [r.get('ruleTag', '') for r in cand['routing']['rules']]
        # 严格递增顺序: api -> block-ip -> thr-quic -> allow-thr-11 -> allow-direct -> block-dom -> block-cnip -> thr-11
        ordered = ['sm-rule-api', 'sm-rule-block-ip', 'sm-rule-thr-quic', 'sm-rule-allow-thr-11',
                   'sm-rule-allow-direct', 'sm-rule-block-dom', 'sm-rule-block-cnip', 'sm-rule-thr-11']
        indices = [rtags.index(tag) for tag in ordered]
        self.assertEqual(indices, sorted(indices))
        self.assertEqual(sub_agent.canonical_hash(sub_agent.strip_agent_artifacts(cand)), sub_agent.canonical_hash(sjc_doc))

        # 4. 校验 Clash 与 sing-box 均已开启 VLESS xudp 包编码
        models.create_node(dict(name='corp-us-xudp', type='reality', server='198.51.100.99', port=443,
                                region='us', pool='corp', multi_user=True, params=dict(uuid='u', pbk='a'*43, sni='apple.com')))
        tok_c = models.create_token(label='测试员', pool='corp')
        self.assertIn('packet-encoding: xudp', self.client.get(f'/sub/{tok_c}/clash.yaml').data.decode())
        self.assertIn('"packet_encoding": "xudp"', self.client.get(f'/sub/{tok_c}/singbox.json').data.decode())



    def test_p13_xhttp_transport_agent_add_and_hy2_port_hopping(self):
        sys.path.insert(0, str(ROOT))
        import yaml as _yaml
        import sub_agent
        from generators import uri_parser, node_validator

        # 1. sub_agent 一键生成 VLESS+Reality+XHTTP 入站、提取节点与多用户无 flow 注入测试
        sjc_doc = {
            'inbounds': [{
                'port': 28513, 'protocol': 'vless', 'tag': 'VLESSReality',
                'settings': {'clients': [{'id': 'static-u1', 'flow': 'xtls-rprx-vision'}], 'decryption': 'none',
                             'fallbacks': [{'dest': '38326', 'xver': 1}]},
                'streamSettings': {'network': 'tcp', 'security': 'reality',
                                   'realitySettings': {'publicKey': 'b'*43, 'privateKey': 'p'*43,
                                                       'serverNames': ['gateway.icloud.com'], 'shortIds': ['']}},
            }],
            'outbounds': [{'tag': 'direct', 'protocol': 'freedom', 'settings': {}}],
            'routing': {'rules': []},
        }
        doc_xh, meta = sub_agent.build_xhttp_reality_inbound(sjc_doc, port=28615, path='/corp-xhttp')
        self.assertEqual((meta['port'], meta['path']), (28615, '/corp-xhttp'))
        xh_ib = next(ib for ib in doc_xh['inbounds'] if ib['tag'] == 'VLESSReality-XHTTP')
        self.assertNotIn('fallbacks', xh_ib['settings'])

        users = [{'token_id': 21, 'email': 'u21@corp.sub', 'uuid': 'emp-uuid-21', 'password': 'pw', 'throttled': False, 'throttle_rate': '2mbps'}]
        transformed = sub_agent.transform_xray_config(doc_xh, users, {'block_bt': True})
        tcp_clients = transformed['inbounds'][0]['settings']['clients']
        xh_clients = transformed['inbounds'][1]['settings']['clients']
        self.assertEqual(tcp_clients[1].get('flow'), 'xtls-rprx-vision')
        self.assertNotIn('flow', xh_clients[1])

        extracted = sub_agent.extract_corp_nodes(doc_xh, '198.51.100.20', 'corp-sjc-1', 'us')
        self.assertEqual(len(extracted), 2)
        for n in extracted:
            models.create_node(n)

        # 再加一个 VLESS+XHTTP+TLS (CDN 保底节点) 与一个带 UDP 端口跳跃的 Hysteria2 节点
        cdn_uri = 'vless://11111111-2222-3333-4444-555555555555@cdn.example.com:443?encryption=none&security=tls&type=xhttp&sni=origin.example.com&host=origin.example.com&fp=chrome&alpn=h2&path=%2Fcdn-xhttp&mode=packet-up#US-CDN-Backup'
        parsed_cdn, errs = uri_parser.parse_text(cdn_uri)
        self.assertEqual(errs, [])
        parsed_cdn[0].update(region='us', pool='corp', multi_user=True)
        models.create_node(parsed_cdn[0])

        models.create_node(dict(
            name='corp-us-hy2', type='hysteria2', server='198.51.100.20', port=30000,
            region='us', pool='corp', multi_user=True,
            params=dict(password='hy2pw', sni='us.example.com', insecure=False, mport='30000-31000', hop_interval=45),
        ))

        tok = models.create_token(label='陈工', pool='corp')

        # 2. Clash Verge (Mihomo) 应拿到全部 4 个节点 (含 2 个 XHTTP + Hy2 端口跳跃)，且结构校验 0 报错
        clash_txt = self.client.get(f'/sub/{tok}/clash.yaml').data.decode()
        self.assertEqual(node_validator.check_clash_config(clash_txt), [])
        clash_cfg = _yaml.safe_load(clash_txt)
        self.assertEqual(len(clash_cfg['proxies']), 4)
        xh_proxies = [p for p in clash_cfg['proxies'] if p.get('network') == 'xhttp']
        self.assertEqual(len(xh_proxies), 2)
        self.assertTrue(all('flow' not in p and 'xhttp-opts' in p for p in xh_proxies))
        hy2_proxy = next(p for p in clash_cfg['proxies'] if p['type'] == 'hysteria2')
        self.assertEqual((hy2_proxy['ports'], hy2_proxy['hop-interval']), ('30000-31000', 45))

        # 3. 小火箭与 v2rayN 应包含 type=xhttp 链接与 mport=30000-31000
        import base64 as _b64
        sr_nodes = _b64.b64decode(self.client.get(f'/sub/{tok}/nodes.txt').data).decode()
        self.assertIn('type=xhttp', sr_nodes)
        self.assertIn('mode=packet-up', sr_nodes)
        self.assertIn('mport=30000-31000', sr_nodes)

        # 4. sing-box / Stash / Loon / 圈X 必须自动过滤掉 XHTTP 节点防导入报错，且 sing-box 正确渲染 server_ports
        sb_cfg = json.loads(self.client.get(f'/sub/{tok}/singbox.json').data.decode())
        self.assertNotIn('xhttp', json.dumps(sb_cfg))
        sb_hy2 = next(o for o in sb_cfg['outbounds'] if o['type'] == 'hysteria2')
        self.assertEqual(sb_hy2['server_ports'], ['30000:31000'])
        self.assertEqual(sb_hy2['hop_interval'], '45s')
        self.assertNotIn('server_port', sb_hy2)

        for legacy_ext in ('stash.yaml', 'loon.lcf', 'quanx.conf'):
            body = self.client.get(f'/sub/{tok}/{legacy_ext}').data.decode()
            self.assertNotIn('xhttp', body.lower(), legacy_ext)



    def test_p14_zero_restart_hot_reload_online_ips_and_office_exempt(self):
        sys.path.insert(0, str(ROOT))
        import stat
        import sub_agent

        self.assertEqual(self.client.put('/api/admin/corp/policy', json={
            'office_ips': '111.9.33.25/32, 183.220.89.162/32', 'default_ip_limit_24h': 2,
        }).status_code, 200)
        tok_s = models.create_token(label='周杰', pool='corp', dept='市场部')
        tid = models.get_token(tok_s)['id']
        hdr = {'Authorization': 'Bearer test-push-only'}

        self.assertEqual(self.client.post('/api/agent/report', headers=hdr, json={
            'source_id': 'corp-sjc-1:xray-new', 'host': 'corp-sjc-1', 'version': '3.4', 'reload_mode': 'hot',
            'stats': [{'token_id': tid, 'up': 20480, 'down': 81920}],
            'online': [{'token_id': tid, 'ips': ['111.9.33.25', '183.220.89.162', '223.104.63.10', '118.112.50.9']}],
        }).status_code, 200)
        a1 = models.get_token(tok_s)
        self.assertEqual((a1['is_online'], a1['activated'], a1['ip_count_24h'], a1['ext_ip_count_24h'], a1['ip_over']),
                         (True, True, 4, 2, False))

        self.client.post('/api/agent/report', headers=hdr, json={
            'source_id': 'corp-sjc-1:xray-new', 'host': 'corp-sjc-1',
            'online': [{'token_id': tid, 'ips': ['36.110.12.88']}], 'stats': [],
        })
        self.assertEqual(models.get_token(tok_s)['ip_over'], True)

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            log_file, mock_xray, cfg_file = td_p / 'api.log', td_p / 'mock-xray', td_p / 'config.json'
            mock_xray.write_text(
                '#!/usr/bin/env python3\nimport json, sys\na = sys.argv[1:]\n'
                'if a[:2] == ["help", "api"]: print("adu rmu ado rmo adrules rmrules statsquery statsonlineiplist"); sys.exit(0)\n'
                'if a[:2] == ["run", "-test"]: json.loads(open(a[3]).read()); sys.exit(0)\n'
                'if a[:2] == ["api", "statsquery"]: print(json.dumps({"stat": []})); sys.exit(0)\n'
                'if a[:2] == ["api", "statsonlineiplist"]: print(json.dumps({"ips": {}})); sys.exit(0)\n'
                f'open({str(log_file)!r}, "a").write(" ".join(a[:2]) + "\\n")\n', encoding='utf-8')
            mock_xray.chmod(mock_xray.stat().st_mode | stat.S_IEXEC)
            cfg_file.write_text(json.dumps({
                'inbounds': [{'port': 28513, 'protocol': 'vless', 'tag': 'VLESSReality',
                              'settings': {'clients': [{'id': 'static-u', 'flow': 'xtls-rprx-vision'}], 'decryption': 'none'},
                              'streamSettings': {'network': 'tcp', 'security': 'reality',
                                                 'realitySettings': {'publicKey': 'b'*43, 'serverNames': ['gateway.icloud.com'], 'shortIds': ['']}}}],
                'outbounds': [{'tag': 'direct', 'protocol': 'freedom', 'settings': {}}, {'tag': 'blackhole', 'protocol': 'blackhole', 'settings': {}}],
                'routing': {'rules': [{'type': 'field', 'network': 'udp,tcp', 'outboundTag': 'direct'}]},
            }), encoding='utf-8')
            ctrl = sub_agent.AgentController({
                'SUB_API': 'http://p.local', 'PUSH_TOKEN': 't', 'NODE_NAME': 'corp-sjc-1', 'NODE_REGION': 'us',
                'NODE_DOMAIN': '', 'SOURCE_ID': 'corp-sjc-1:xray-new', 'NODE_POOL': 'corp', 'NIC_INTERFACE': '',
                'REPORT_NIC': '0', 'XRAY_SERVICE': 'xray-new', 'XRAY_BIN': str(mock_xray), 'XRAY_CONFIG': str(cfg_file),
                'KEEP_STATIC_CLIENTS': '1', 'API_PORT': '10085', 'SHAPER_PORT': '10086', 'SYNC_INTERVAL': '60', 'STATE_DIR': str(td_p / 'st'),
            })
            restarts, roster = [], [{'token_id': 1, 'email': 'u1@corp.sub', 'uuid': 'u-1', 'password': 'p1', 'throttled': False, 'throttle_rate': '2mbps'}]
            def fake_http(m, url, tok, payload=None, timeout=12):
                if url.endswith('/api/agent/config'): return {'users': copy.deepcopy(roster), 'l7_block': {'block_bt': True}}
                return {'throttled': {u['token_id']: u['throttle_rate'] for u in roster if u['throttled']}}
            with patch.object(sub_agent, 'http_json', side_effect=fake_http),                  patch.object(sub_agent, 'get_service_proc_sig', return_value='706:998877'),                  patch.object(sub_agent, 'restart_xray_checked', side_effect=lambda s: restarts.append(s)):
                self.assertEqual((ctrl.sync_once()['reload_mode'], len(restarts)), ('restart', 1))
                roster[0]['throttled'] = True
                roster.append({'token_id': 2, 'email': 'u2@corp.sub', 'uuid': 'u-2', 'password': 'p2', 'throttled': False, 'throttle_rate': '2mbps'})
                self.assertEqual((ctrl.sync_once()['reload_mode'], len(restarts)), ('hot', 1))
                roster.pop(); roster[0]['throttled'] = False
                self.assertEqual((ctrl.sync_once()['reload_mode'], len(restarts)), ('hot', 1))
            calls = log_file.read_text(encoding='utf-8')
            for cmd in ('api adu', 'api ado', 'api adrules', 'api rmu', 'api rmrules', 'api rmo'):
                self.assertIn(cmd, calls)



    def test_p15_dual_xray_client_split_schemes_and_nekobox_ua(self):
        # 1. 同一员工名下同时存在老核 xray (no_sr=True) 与新核 xray-new (sr_only=True)
        models.create_node(dict(
            name='corp-sjc-1-Reality', type='reality', server='198.51.100.20', port=26513,
            region='us', pool='corp', multi_user=True,
            params=dict(uuid='u-old', pbk='a'*43, sni='gateway.icloud.com', no_sr=True),
        ))
        models.create_node(dict(
            name='corp-sjc-1-SR-Reality', type='reality', server='198.51.100.20', port=28513,
            region='us', pool='corp', multi_user=True,
            params=dict(uuid='u-new', pbk='b'*43, sni='gateway.icloud.com', sr_only=True),
        ))
        tok = models.create_token(label='林工', pool='corp')

        # Clash / Loon / QuanX / NekoBox 只拿 26513 (老核兼容线)，绝不混入 28513
        for path in (f'/sub/{tok}/clash.yaml', f'/sub/{tok}/loon.lcf', f'/sub/{tok}/quanx.conf', f'/sub/{tok}/quanx-nodes.txt'):
            r = self.client.get(path)
            body = r.data.decode()
            self.assertIn('26513', body, path)
            self.assertNotIn('28513', body, path)

        # Shadowrocket 只拿 28513 (新核专享线) 且 Content-Disposition 后缀为标准 .conf
        import base64 as _b64
        sr_raw = _b64.b64decode(self.client.get(f'/sub/{tok}/nodes.txt').data).decode()
        self.assertIn(':28513?', sr_raw)
        self.assertNotIn(':26513?', sr_raw)
        r_sr_conf = self.client.get(f'/sub/{tok}/shadowrocket.conf')
        self.assertIn('.conf', r_sr_conf.headers.get('Content-Disposition', ''))

        # NekoBox UA 访问 /sub/<tok> 或误贴 /sub/<tok>/guide 均必须拿到 Base64 URI 而非 singbox.json 或 HTML
        for url in (f'/sub/{tok}', f'/sub/{tok}/guide'):
            r_nb = self.client.get(url, headers={'User-Agent': 'NekoBox/1.3.4 (Prefer ClashMeta)'})
            decoded = _b64.b64decode(r_nb.data).decode()
            self.assertIn('vless://', decoded)
            self.assertIn(':26513?', decoded)

        # 引导页包含标准保留 = 填充的 b64Std、Loon/圈X 专属 Scheme 以及单节点原生 vless:// 列表
        guide = self.client.get(f'/sub/{tok}/guide').data.decode()
        for kw in ('loon://import?sub=', 'quantumult-x:///add-resource?remote-resource=', 'b64Std(', 'directNodesCard'):
            self.assertIn(kw, guide)



    def test_p16_rich_loon_quanx_no_mitm_nekobox_title_and_grace_rotation(self):
        sys.path.insert(0, str(ROOT))
        import sub_agent

        models.create_node(dict(
            name='corp-sjc-1-Reality', type='reality', server='198.51.100.20', port=26513,
            region='us', pool='corp', multi_user=True,
            params=dict(uuid='u-base', pbk='a'*43, sni='gateway.icloud.com'),
        ))
        tok = models.create_token(label='赵敏', pool='corp', dept='海外运营')
        tok_before = models.get_token(tok)
        old_uuid = tok_before['client_uuid']

        loon_body = self.client.get(f'/sub/{tok}/loon.lcf').data.decode()
        self.assertIn('tag=小红书运营, enabled=true', loon_body)
        self.assertIn('tag=OpenAI, enabled=true', loon_body)
        self.assertIn('美国 = url-test, 美国-Reality', loon_body)
        self.assertNotIn('香港 = url-test', loon_body)
        self.assertNotIn('[Mitm]', loon_body)
        self.assertNotIn('ca-p12', loon_body)

        qx_body = self.client.get(f'/sub/{tok}/quanx.conf').data.decode()
        self.assertIn('tag=OpenAI, force-policy=AI 平台', qx_body)
        self.assertIn('url-latency-benchmark=美国, 美国-Reality', qx_body)
        self.assertNotIn('url-latency-benchmark=香港', qx_body)
        self.assertNotIn('ca-p12', qx_body.lower())

        sr_body = self.client.get(f'/sub/{tok}/shadowrocket.conf').data.decode()
        self.assertNotIn('[mitm]', sr_body.lower())

        r_nb = self.client.get(f'/sub/{tok}?target=nekobox', headers={'User-Agent': 'NekoBox/1.3'})
        self.assertNotIn('.txt', r_nb.headers.get('Content-Disposition', ''))
        self.assertTrue(r_nb.headers.get('Profile-Title', '').startswith('base64:'))

        guide_corp = self.client.get(f'/sub/{tok}/guide').data.decode()
        self.assertNotIn('vless://', guide_corp)
        self.assertNotIn('198.51.100.20', guide_corp)
        self.assertNotIn(old_uuid, guide_corp)

        r_rot = self.client.post('/api/admin/corp/rotate-uuids', json={'grace_hours': 48})
        self.assertEqual(r_rot.status_code, 200)
        new_uuid = models.get_token(tok)['client_uuid']
        self.assertNotEqual(new_uuid, old_uuid)
        self.assertIn(new_uuid, self.client.get(f'/sub/{tok}/clash.yaml').data.decode())
        self.assertNotIn(old_uuid, self.client.get(f'/sub/{tok}/clash.yaml').data.decode())

        hdr = {'Authorization': 'Bearer test-push-only'}
        ag_users = self.client.get('/api/agent/config', headers=hdr).json['users']
        uuids_on_node = {u['uuid'] for u in ag_users if u['token_id'] == tok_before['id']}
        self.assertEqual(uuids_on_node, {old_uuid, new_uuid})

        for u in ag_users:
            u['throttled'] = True
        doc = {'inbounds': [{'port': 26513, 'protocol': 'vless', 'tag': 'R1', 'settings': {'clients': []},
                             'streamSettings': {'network': 'tcp', 'security': 'reality', 'realitySettings': {'publicKey': 'a'*43}}}],
               'outbounds': [{'tag': 'direct', 'protocol': 'freedom', 'settings': {}}], 'routing': {'rules': []}}
        cand = sub_agent.transform_xray_config(doc, ag_users, {'block_bt': True})
        thr_tags = [o['tag'] for o in cand['outbounds'] if o['tag'].startswith('sm-thr-')]
        self.assertEqual(len(thr_tags), len(set(thr_tags)))



    def test_p17_cf_realip_group_order_quanx_12_modules_and_appstore_downloads(self):
        import yaml as _yaml
        from rich_templates import QUANX_REQUIRED_SECTIONS

        models.create_node(dict(
            name='corp-sjc-1-Reality', type='reality', server='198.51.100.55', port=26513,
            region='us', pool='corp', multi_user=True,
            params=dict(uuid='u-1', pbk='a'*43, sni='gateway.icloud.com'),
        ))
        tok = models.create_token(label='孙工', pool='corp', dept='研发部')

        # 1. 验证 Cloudflare 边缘 IP 穿透还原 + 节点自身回源 IP 免计入员工 24h 设备数
        for cf_edge in ('172.70.10.21', '104.21.33.8', '162.158.90.4'):
            self.client.get(f'/sub/{tok}/clash.yaml', headers={
                'X-Real-IP': cf_edge,
                'X-Forwarded-For': f'223.104.66.88, {cf_edge}',
                'CF-Connecting-IP': '223.104.66.88',
            })
        # 员工连着代理节点 (198.51.100.55) 刷新订阅时，节点自身 IP 自动豁免不计入 24h 设备数
        self.client.get(f'/sub/{tok}/clash.yaml', headers={'X-Real-IP': '198.51.100.55'})
        tok_info = models.get_token(tok)
        self.assertEqual(tok_info['ip_count_24h'], 1)

        # 2. 验证 Clash / Loon / QuanX / Shadowrocket 策略组第 1 组为节点选择、第 2 组为手动选择，且 Loon 组名无重复 Emoji
        cl_doc = _yaml.safe_load(self.client.get(f'/sub/{tok}/clash.yaml').data.decode())
        self.assertEqual([g['name'] for g in cl_doc['proxy-groups'][:3]], ['🚀 节点选择', '🚀 自动选择', '🌐 手动选节点'])

        loon_body = self.client.get(f'/sub/{tok}/loon.lcf').data.decode()
        pg_lines = [ln.split('=', 1)[0].strip() for ln in loon_body.split('[Proxy Group]', 1)[1].split('[Rule]', 1)[0].splitlines() if '=' in ln]
        self.assertEqual(pg_lines[:3], ['节点选择', '自动选择', '手动选择'])
        for gname in pg_lines:
            self.assertNotIn('🚀', gname)
            self.assertNotIn('🇺🇸', gname)

        # 3. 验证 Quantumult X 完整包含全部 12 个强制模块段 (修复缺少 [server_remote] 报错) 且无任何 MitM 参数
        qx_body = self.client.get(f'/sub/{tok}/quanx.conf').data.decode()
        for req_sec in QUANX_REQUIRED_SECTIONS:
            self.assertIn(req_sec, qx_body.lower())
        qx_pols = [ln.split(',', 1)[0].split('=', 1)[1].strip() for ln in qx_body.split('[policy]', 1)[1].split('[server_remote]', 1)[0].splitlines() if '=' in ln]
        self.assertEqual(qx_pols[:3], ['节点选择', '自动选择', '手动选择'])

        # 4. 验证动态添加网盘下载地址 API 与 iOS App Store 纯净提示语
        r_dl = self.client.put('/api/admin/downloads', json={
            'pool': 'corp',
            'downloads': {
                'android': [
                    {'name': 'FlClash', 'version': 'v0.8', 'url': 'https://pan.example.com/flclash.apk', 'code': 'ab12', 'recommended': True},
                    {'name': 'NekoBox for Android', 'version': 'v1.3', 'url': 'https://pan.example.com/nekobox.apk', 'code': 'cd34', 'recommended': True},
                ],
                'windows': [], 'macos': [],
            },
            'ios_appstore_note': 'iPhone 仅限通过外区 App Store 安装客户端',
        })
        self.assertEqual(r_dl.status_code, 200)
        guide_html = self.client.get(f'/sub/{tok}/guide').data.decode()
        self.assertIn('https://pan.example.com/nekobox.apk', guide_html)
        self.assertIn('iOS 仅限 App Store 安装', guide_html)



    def test_p18_six_clients_auto_urltest_smart_corp_us_and_crisp_favicon(self):
        import json as _json
        import yaml as _yaml

        # 企业池同时投入美国主力机与香港低延迟备用机
        models.create_node(dict(
            name='corp-sjc-1-Reality', type='reality', server='198.51.100.10', port=26513,
            region='us', pool='corp', multi_user=True,
            params=dict(uuid='u-us', pbk='a'*43, sni='gateway.icloud.com'),
        ))
        models.create_node(dict(
            name='corp-hk-1-Reality', type='reality', server='198.51.100.20', port=26513,
            region='hk', pool='corp', multi_user=True,
            params=dict(uuid='u-hk', pbk='b'*43, sni='gateway.icloud.com'),
        ))
        tok = models.create_token(label='陈工', pool='corp')

        # 1. Clash Verge & Stash: #1 🚀 节点选择(首项->🚀 自动选择) -> #2 🚀 自动选择 -> #3 🌐 手动选节点
        #    且企业池 🚀 自动选择 仅测美国节点 (绝不混入香港节点防低延迟吸流)，手动选节点含美+港全部节点
        r_cl = self.client.get(f'/sub/{tok}/clash.yaml')
        self.assertIn('/guide', r_cl.headers.get('Profile-Web-Page-Url', ''))
        cl = _yaml.safe_load(r_cl.data.decode())
        self.assertEqual([g['name'] for g in cl['proxy-groups'][:3]], ['🚀 节点选择', '🚀 自动选择', '🌐 手动选节点'])
        self.assertEqual(cl['proxy-groups'][0]['proxies'][:2], ['🚀 自动选择', '🌐 手动选节点'])

        st = _yaml.safe_load(self.client.get(f'/sub/{tok}/stash.yaml').data.decode())
        st_auto = next(g for g in st['proxy-groups'] if g['name'] == '🚀 自动选择')
        st_man = next(g for g in st['proxy-groups'] if g['name'] == '🌐 手动选节点')
        self.assertTrue(all('美国' in p for p in st_auto['proxies']))
        self.assertTrue(any('香港' in p for p in st_man['proxies']))

        # 2. Loon & QuanX: 默认指向自动选择，企业自动选择仅含美国节点，且图标 URL 全部独立不重样
        loon_txt = self.client.get(f'/sub/{tok}/loon.lcf').data.decode()
        self.assertIn('节点选择 = select, 自动选择, 手动选择', loon_txt)
        self.assertIn('自动选择 = url-test, 美国-Reality,', loon_txt)
        self.assertNotIn('香港-Reality', loon_txt.split('自动选择 =')[1].splitlines()[0])
        self.assertIn('xiaohongshu.png', loon_txt)

        qx_txt = self.client.get(f'/sub/{tok}/quanx.conf').data.decode()
        self.assertIn('static=节点选择, 自动选择, 手动选择', qx_txt)
        self.assertIn('url-latency-benchmark=自动选择, 美国-Reality,', qx_txt)

        # 3. Shadowrocket & sing-box: 同样具备 🚀 自动选择 并排在第 2 位、作为 🚀 节点选择 首选
        sr_txt = self.client.get(f'/sub/{tok}/shadowrocket.conf').data.decode()
        self.assertIn('🚀 节点选择 = select, 🚀 自动选择, 🌐 手动选节点', sr_txt)
        self.assertIn('🚀 自动选择 = url-test,', sr_txt)

        sb = _json.loads(self.client.get(f'/sub/{tok}/singbox.json').data.decode())
        sb_main = next(o for o in sb['outbounds'] if o.get('tag') == '🚀 节点选择')
        sb_auto = next(o for o in sb['outbounds'] if o.get('tag') == '🚀 自动选择')
        self.assertEqual(sb_main['outbounds'][0], '🚀 自动选择')
        self.assertEqual(sb_auto['type'], 'urltest')
        self.assertTrue(all('美国' in p for p in sb_auto['outbounds']))

        # 4. 引导页 Favicon 已补齐完整星枢棱镜路径与 128px Canvas 绘制 (不再是纯色黑块)
        gd = self.client.get(f'/sub/{tok}/guide').data.decode()
        self.assertIn('drawGuideFavicon()', gd)
        self.assertIn('/sub/favicon.svg?v=3.8.1', gd)
        self.assertEqual(self.client.get('/sub/favicon.svg').status_code, 200)



    def test_p19_multi_tenant_rbac_shared_ratio_cap_and_brand(self):
        with self.client.session_transaction() as sess:
            sess['is_admin'] = True
            sess['admin_role'] = 'super'
        for nm, ip, reg, sid in (('corp-sjc-1-R','198.51.100.11','us','corp-sjc-1:dual'), ('corp-hk-1-R','198.51.100.22','hk','corp-hk-1:dual')):
            models.create_node(dict(name=nm, type='reality', server=ip, port=26513, region=reg, pool='corp', source_id=sid, source_key=nm, multi_user=True, params=dict(uuid='u-1', pbk='a'*43, sni='gateway.icloud.com')))
        self.client.put('/api/admin/servers/billing/corp-sjc-1', json={'pool':'corp','monthly_quota_gb':2000,'billing_day':1})
        self.client.put('/api/admin/servers/billing/corp-hk-1', json={'pool':'corp','monthly_quota_gb':1000,'billing_day':1})
        t1_obj = models.get_token(models.create_token(label='T1Emp', pool='corp', tenant_id=1))

        r2 = self.client.post('/api/admin/tenants', json={
            'name':'acme', 'sub_base_url':'https://sub.acme.example.com', 'brand_title':'Acme Office Net',
            'monthly_quota_gb':1.0, 'billing_day':1, 'over_action':'throttle', 'over_throttle_rate':'1mbps',
            'server_shares':{'corp-sjc-1':30}, 'admin_username':'corp_it', 'admin_password':'Password123!',
        })
        self.assertEqual(r2.status_code, 201)
        t2_id = r2.json['tenant']['id']

        cs = self.client.application.test_client()
        self.assertEqual(cs.post('/api/login', json={'username':'corp_it','password':'Password123!'}).status_code, 200)
        boot = cs.get('/api/bootstrap').json
        self.assertEqual((boot['role'], len(boot['tokens']), len(boot['nodes'])), ('tenant', 0, 1))
        self.assertEqual(boot['nodes'][0]['server'], '受管专线节点')
        self.assertEqual(boot['server_billing'][0]['monthly_quota_gb'], 600.0)
        self.assertEqual(cs.get('/api/admin/templates/clash').status_code, 403)
        self.assertEqual(cs.get('/api/admin/backup/export').status_code, 403)
        self.assertEqual(cs.delete(f"/api/admin/tokens/{t1_obj['id']}").status_code, 403)

        tok2 = cs.post('/api/admin/tokens', json={'label':'acmeWang','daily_quota_gb':10}).json['token']
        cs.put('/api/admin/downloads', json={'pool':'corp','downloads':{'windows':[{'name':'BClash','url':'https://dl.acme.example.com/c.exe','recommended':True}],'macos':[],'android':[]}})
        self.assertEqual([x['url'] for x in models.get_client_downloads_config('corp', tenant_id=1)['downloads']['windows'] if x.get('url')], [])
        gd = self.client.get(f'/sub/{tok2}/guide').data.decode()
        for kw in ('Acme Office Net', 'https://sub.acme.example.com/sub/', 'https://dl.acme.example.com/c.exe'):
            self.assertIn(kw, gd)
        cl = self.client.get(f'/sub/{tok2}/clash.yaml').data.decode()
        self.assertTrue('美国' in cl and '香港' not in cl)

        pt = self.client.get('/api/push-token').json['push_token']
        hdr = {'Authorization': f'Bearer {pt}'}
        uid2 = models.get_token(tok2)['id']
        self.assertNotIn(uid2, {u['token_id'] for u in self.client.get('/api/agent/config?source_id=corp-hk-1:dual', headers=hdr).json['users']})
        self.assertIn(uid2, {u['token_id'] for u in self.client.get('/api/agent/config?source_id=corp-sjc-1:dual', headers=hdr).json['users']})

        rep = self.client.post('/api/agent/report', headers=hdr, json={'source_id':'corp-sjc-1:dual','host':'corp-sjc-1','stats':[{'token_id':uid2,'up':200*1024**2,'down':1100*1024**2}]}).json
        self.assertEqual(rep['throttled'].get(str(uid2)) or rep['throttled'].get(uid2), '1mbps')
        sh = next(x for s in self.client.get('/api/admin/servers/billing?pool=corp').json['servers'] if s['host']=='corp-sjc-1' for x in s['tenant_shares'] if x['tenant_id']==t2_id)
        self.assertEqual(sh['allocated_gb'], 600.0)

        self.client.put(f'/api/admin/tenants/{t2_id}', json={'over_action':'pause'})
        self.assertIn('企业本月流量已达上限', self.client.get(f'/sub/{tok2}/clash.yaml').data.decode())



    def test_p20_deleted_server_billing_does_not_resurrect_on_agent_report(self):
        with self.client.session_transaction() as sess:
            sess['is_admin'] = True
            sess['admin_role'] = 'super'
        pt = self.client.get('/api/push-token').json['push_token']
        hdr = {'Authorization': f'Bearer {pt}'}
        self.client.post('/api/agent/report', headers=hdr, json={'source_id':'ghost-1:dual','host':'ghost-1','nic':{'iface':'eth0','rx':100,'tx':200}})
        self.assertIn('ghost-1', [s['host'] for s in self.client.get('/api/admin/servers/billing').json['servers']])
        self.assertEqual(self.client.delete('/api/admin/servers/billing/ghost-1').status_code, 200)
        self.client.post('/api/agent/report', headers=hdr, json={'source_id':'ghost-1:dual','host':'ghost-1','nic':{'iface':'eth0','rx':300,'tx':400}})
        self.assertNotIn('ghost-1', [s['host'] for s in self.client.get('/api/admin/servers/billing').json['servers']])
        self.assertEqual(self.client.put('/api/admin/servers/billing/ghost-1', json={'pool':'corp','monthly_quota_gb':500}).status_code, 200)
        self.assertIn('ghost-1', [s['host'] for s in self.client.get('/api/admin/servers/billing').json['servers']])


class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.bin=self.root/'bin';self.bin.mkdir()
        self.env=dict(os.environ,PATH=str(self.bin)+':'+os.environ['PATH'])

    def stub(self,name,text):
        p=self.bin/name;p.write_text('#!/usr/bin/env python3\n'+text);p.chmod(0o755)

    def test_push_four_and_reality_only_and_server_failure(self):
        self.stub('curl', '''import json,os,sys
args=sys.argv[1:];data=json.loads(args[args.index('--data-binary')+1]);open(os.environ['CAPTURE'],'w').write(json.dumps(data))
if os.environ.get('FAIL_HTTP'): sys.exit(22)
print(json.dumps(dict(ok=True,sync_version=1,deactivated=0,results=[dict(id=i+1,created=True) for i,n in enumerate(data['nodes'])])))
''')
        env=dict(self.env,SUB_API='http://test.invalid',PUSH_TOKEN='test',SERVER_IP='192.0.2.10',REGION='jp',NODE_NAME='host',
                 UUID='test',realityPublicKey='a'*43,realityDestDomain='example.com',HY2_PORT='1443',HY2_PASSWORD='quote"newline\n',
                 TUIC_PORT='2443',TUIC_UUID='test',TUIC_PASSWORD='test',SS_PORT='3443',SS_PASSWORD='test',CAPTURE=str(self.root/'payload'))
        r=subprocess.run(['bash',str(ROOT/'push_to_sub.sh')],env=env,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr);payload=json.loads((self.root/'payload').read_text())
        self.assertEqual(len(payload['nodes']),4);self.assertEqual(payload['nodes'][1]['params']['password'],'quote"newline\n')
        for key in ['HY2_PORT','HY2_PASSWORD','TUIC_PORT','TUIC_UUID','TUIC_PASSWORD','SS_PORT','SS_PASSWORD']:env.pop(key)
        env.update(PUSH_MODE='reality',SOURCE_KEY='reality-add-20000')
        r=subprocess.run(['bash',str(ROOT/'push_to_sub.sh')],env=env,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr);payload=json.loads((self.root/'payload').read_text())
        self.assertEqual(len(payload['nodes']),1);self.assertEqual(payload['mode'],'merge');self.assertEqual(payload['source_id'],'host:sing-box-extra')
        env['FAIL_HTTP']='1';self.assertNotEqual(subprocess.run(['bash',str(ROOT/'push_to_sub.sh')],env=env,capture_output=True).returncode,0)

    def test_xray_multiple_reality_keeps_each_sni(self):
        config=self.root/'xray.json'
        config.write_text(json.dumps({'inbounds':[
            {'tag':f'reality-{i}','protocol':'vless','port':443+i,'settings':{'clients':[{'id':'test'}]},
             'streamSettings':{'security':'reality','network':'tcp','realitySettings':{'publicKey':'a'*43,'shortIds':[''],'serverNames':[f'sni{i}.example.com']}}}
            for i in [1,2]]}))
        self.stub('curl', r'''import json,os,sys
args=sys.argv[1:];data=json.loads(args[args.index('--data-binary')+1]);open(os.environ['CAPTURE'],'w').write(json.dumps(data))
print(json.dumps(dict(ok=True,sync_version=1,deactivated=0,results=[dict(id=i+1) for i,n in enumerate(data['nodes'])])))
''')
        env=dict(self.env,XRAY_CONFIG=str(config),NGINX_MAIN=str(self.root/'absent-nginx'),NODE_DOMAIN='node.example.com',NODE_REGION='jp',NODE_NAME='host',SUB_API='http://test.invalid',PUSH_TOKEN='test',CAPTURE=str(self.root/'payload'))
        r=subprocess.run(['bash',str(ROOT/'xray_to_sub.sh')],env=env,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        payload=json.loads((self.root/'payload').read_text())
        self.assertEqual([n['params']['sni'] for n in payload['nodes']],['sni1.example.com','sni2.example.com'])
        self.assertEqual([n['source_key'] for n in payload['nodes']],['reality:reality-1','reality:reality-2'])

    def test_route_patch_retains_existing_rules(self):
        script=(ROOT/'reality.sh').read_text().split('patchRoute() {',1)[1]
        program=script.split("jq --arg blockbt",1)[1].split("'",2)[1]
        original={'outbounds':[{'type':'direct','tag':'direct'}], 'route':{'final':'direct','rules':[{'domain':['example.com'],'outbound':'direct'}]}}
        result=subprocess.run(['jq','--arg','blockbt','1',program],input=json.dumps(original),capture_output=True,text=True,check=True)
        modified=json.loads(result.stdout)
        self.assertEqual(modified['route']['final'],'direct')
        self.assertEqual(modified['route']['rules'][1:],original['route']['rules'])
        result=subprocess.run(['jq','--arg','blockbt','0',program],input=json.dumps(modified),capture_output=True,text=True,check=True)
        self.assertEqual(json.loads(result.stdout)['route'],original['route'])

    def test_offline_restore_success_invalid_and_rollback(self):
        appdir=self.root/'app';(appdir/'data').mkdir(parents=True);(appdir/'backend').symlink_to(ROOT/'backend',target_is_directory=True)
        (appdir/'.env').write_text('');(appdir/'docker-compose.yml').write_text('services: {}')
        previous=models.DB_PATH
        try:
            models.DB_PATH=str(appdir/'data/sub.db');models.init_db();models.set_setting('marker','old')
            backup=self.root/'candidate.db';snapshot(models.DB_PATH,backup)
            with sqlite3.connect(backup) as c:c.execute("UPDATE settings SET value='new' WHERE key='marker'")
            self.stub('docker', r'''import os,sys
with open(os.environ['DOCKER_LOG'],'a') as f:f.write(' '.join(sys.argv[1:])+'\n')
if 'exec' in sys.argv and os.environ.get('FAIL_HEALTH')=='1':sys.exit(1)
''')
            self.stub('sleep','pass\n')
            env=dict(self.env,APP_DIR=str(appdir),RESTORE_DB=str(backup),RESTORE_YES='1',DOCKER_LOG=str(self.root/'docker.log'))
            r=subprocess.run(['bash',str(ROOT/'restore.sh')],env=env,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr);self.assertEqual(models.get_setting('marker'),'new')
            models.set_setting('marker','before-failure');env['FAIL_HEALTH']='1'
            r=subprocess.run(['bash',str(ROOT/'restore.sh')],env=env,capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0);self.assertEqual(models.get_setting('marker'),'before-failure')
            log=self.root/'docker.log';log.write_text('');bad=self.root/'bad.db';bad.write_text('bad');env['RESTORE_DB']=str(bad)
            r=subprocess.run(['bash',str(ROOT/'restore.sh')],env=env,capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0);self.assertNotIn('stop',log.read_text());self.assertEqual(models.get_setting('marker'),'before-failure')
        finally:models.DB_PATH=previous


if __name__ == '__main__':
    unittest.main(verbosity=2)
