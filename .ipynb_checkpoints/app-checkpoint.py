from flask import Flask, render_template, request, jsonify, send_file, session
import numpy as np
import pandas as pd
import os
from scipy.interpolate import interp1d
import matplotlib.pyplot as plt
import base64
from io import BytesIO
import re
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import LoginManager, login_user, logout_user, current_user, login_required, UserMixin
from flask_sqlalchemy import SQLAlchemy
import matplotlib
import argparse
from datetime import datetime, timedelta
from flask_cors import CORS
import json
import glob

from mydef.mycreat_dbdata import *
from cell_params import (get_cell_params, pick_erate, as_arrays,
                         snap_list, lookup_rte, format_snap_note,
                         rate_data_source, cycle_data_source,
                         nearest_measured_rate, build_extrapolator,
                         corr_param_at)

# 设置matplotlib为非交互式后端
matplotlib.use('Agg')

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your_secret_key_here'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///soh_database.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
# 在创建 app 后添加
CORS(app, supports_credentials=True, resources={r"/api/*": {"origins": "*"}})

db = SQLAlchemy(app)
login_manager = LoginManager(app)
# 修改这一行
login_manager.login_view = 'api_login'  # 改为实际存在的登录路由名称
login_manager.login_message = '请登录以访问此页面'
login_manager.login_message_category = 'warning'


# 添加未授权访问的自定义处理程序
@login_manager.unauthorized_handler
def unauthorized():
    return jsonify({'success': False, 'message': '未授权访问，请先登录'}), 401


# 用户模型
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), index=True, unique=True)
    email = db.Column(db.String(120), index=True, unique=True)
    password_hash = db.Column(db.String(128))
    department = db.Column(db.String(120))
    phone = db.Column(db.String(20))
    registration_date = db.Column(db.DateTime, default=datetime.utcnow)
    last_login = db.Column(db.DateTime)
    analysis_count = db.Column(db.Integer, default=0)
    avg_soh = db.Column(db.Float, default=0.0)
    report_downloads = db.Column(db.Integer, default=0)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            'id': self.id,
            'username': self.username,
            'email': self.email,
            'department': self.department if self.department else '电芯研发部',
            'phone': self.phone if self.phone else '138****1234',
            'registration_date': self.registration_date.strftime('%Y-%m-%d'),
            'last_login': self.last_login.strftime('%Y-%m-%d %H:%M') if self.last_login else datetime.utcnow().strftime(
                '%Y-%m-%d %H:%M'),
            'analysis_count': self.analysis_count,
            'avg_soh': self.avg_soh,
            'report_downloads': self.report_downloads,
            'last_analysis': (datetime.utcnow() - timedelta(days=2)).strftime('%Y-%m-%d')  # 示例数据
        }


# 数据库初始化函数
def initialize_database():
    """自动检查并初始化数据库"""
    db_file = 'soh_database.db'

    # 确保在应用上下文中执行
    with app.app_context():
        # 检查数据库文件是否存在
        if not os.path.exists(db_file):
            app.logger.info("首次启动 - 创建新数据库...")
            try:
                # 创建所有表
                db.create_all()

                # 创建管理员用户（如果不存在）
                admin_email = "admin@jinkosolar.com"
                if not User.query.filter_by(email=admin_email).first():
                    admin = User(username="管理员", email=admin_email)
                    admin.set_password("Admin@123")
                    db.session.add(admin)
                    app.logger.info("已创建管理员用户")
                else:
                    app.logger.info("管理员用户已存在，跳过创建")

                # 创建示例用户（如果不存在）

                users = [("杨子祥", "zixiang.yang@jinkosolar.com"),
                         ("陈淑青", "shuqing.chen@jinkosolar.com"),
                         ("廖龙辉", "longhui.liao@jinkosolar.com"),
                         ("张佳卫", "jiawei.zhang2@jinkosolar.com"),
                         ("朱清", "qing.zhu@jinkosolar.com"),
                         ("杨昊", "hao.yang3@jinkosolar.com"),
                         ("赵栋栋", "dora.zhao@jinkosolar.com"),
                         ("李洋", "yang.li13@jinkosolar.com"),
                         ("赵亚敏", "yamin.zhao@jinkosolar.com"),
                         ("朱俊杰", "junjie.zhu@jinkosolar.com"),
                         ("卓雅钟", "yazhong.zhuo@jinkosolar.com"),
                         ("张瑞", "rui.zhang5@jinkosolar.com"),
                         ("殷伟豪", "paul.yin@jinkosolar.com"),
                         ("方真毅", "felix.fang@jinkosolar.com"),
                         ("李佳丽", "kristin.li@jinkosolar.com"),
                         ("李丹阳", "danyang.li@jinkosolar.com"),
                         ("王明阳", "mingyang.wang@jinkosolar.com"),
                         ("胡家伟", "michael.hu@jinkosolar.com"),
                         ("周有杰", "youjie.zhou@jinkosolar.com"),
                         ("刘浩", "hao.liu@jinkosolar.com"),
                         ("袁相鹏", "xiangpeng.yuan@jinkosolar.com"),
                         ("黄未央", "rachel.huang@jinkosolar.com"),
                         ("陈思渊", "wade.chen@jinkosolar.com"),
                         ("赵沈缘", "jason.zhao@jinkosolar.com"),
                         ("许冉", "ran.xu2@jinkosolar.com"),
                         ("朱伊茗", "julia.zhu2@jinkosolar.com"),
                         ("卢泓全", "hongquan.lu1@jinkosolar.com"),
                         ("王金生", "jinsheng.wang@jinkosolar.com"),
                         ("王锐", "rui.wang14@jinkosolar.com"),
                         ("侯松峰", "songfeng.hou@jinkosolar.com"),
                         ("顾升学", "shengxue.gu@jinkosolar.com"),
                         ("张弛", "chi.zhang8@jinkoess.com"),
                         ("侯松峰_2", "songfeng.hou@jinkoess.com"),
                         ("张洋", "yang.zhang17@jinkoess.com"),
                         ("李匡衡","kuangheng.li1@jinkoess.com"),
                         ("王明阳2","mingyang.wang@jinkoess.com"),
                         ("李炎", "haftamu.lemlem@jinkoess.com"),
                         ("陈欣光", "xinguang.chen@jinkoess.com"),
                         ("雷克兵", "kebing.lei@jinkoess.com")
                         ]

                created_count = 0
                for username, email in users:
                    # 通过邮箱检查用户是否存在（邮箱也是唯一的）
                    if not User.query.filter_by(email=email).first():
                        user = User(username=username, email=email)
                        user.set_password("Password@123")
                        db.session.add(user)
                        created_count += 1
                        app.logger.info(f"已创建用户: {username} ({email})")
                    else:
                        app.logger.info(f"用户已存在，跳过创建: {email}")

                db.session.commit()
                app.logger.info(f"示例用户初始化完成，新增 {created_count} 个用户")

            except Exception as e:
                app.logger.error(f"数据库初始化失败: {str(e)}")
                db.session.rollback()
        else:
            app.logger.info("数据库文件已存在，跳过初始化")


def create_user(username, email, password):
    """安全创建用户（带错误处理）"""
    if User.query.filter_by(email=email).first():
        app.logger.warning(f"用户已存在，跳过创建: {email}")
        return False

    try:
        user = User(username=username, email=email)
        user.set_password(password)
        db.session.add(user)
        return True
    except Exception as e:
        app.logger.error(f"创建用户失败: {email} - {str(e)}")
        return False


# 调用初始化函数
initialize_database()


# 登录管理器回调
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


@app.route('/api/auth/login', methods=['POST'])
def api_login():
    app.logger.info("Received login request")
    data = request.get_json()
    if not data:
        app.logger.error("No data received in login request")
        return jsonify({'success': False, 'message': '缺少必要参数'}), 400

    email = data.get('email', '').strip().lower()
    password = data.get('password', '')
    remember_me = data.get('remember_me', False)

    # 查找用户
    user = User.query.filter_by(email=email).first()
    if not user:
        app.logger.warning(f"User not found for email: {email}")
        return jsonify({'success': False, 'message': '邮箱错误'}), 401

    # 验证密码
    if not user.check_password(password):
        app.logger.warning(f"Password incorrect for email: {email}")
        return jsonify({'success': False, 'message': '密码错误'}), 401

    # 记录登录时间
    user.last_login = datetime.utcnow()
    db.session.commit()

    # 登录用户
    login_user(user, remember=remember_me)
    app.logger.info(f"User logged in: {email}")

    # 返回登录成功响应，由前端跳转到主页
    return jsonify({
        'success': True,
        'message': '登录成功',
        'redirectUrl': '/'
    }), 200


@app.route('/api/auth/logout', methods=['POST'])
@login_required
def api_logout():
    logout_user()
    return jsonify({'success': True, 'message': '您已成功登出'}), 200


@app.route('/api/auth/change-password', methods=['POST'])
def api_change_password():
    data = request.get_json()
    # 检查必要参数 - 使用password作为当前密码参数
    if not data or 'email' not in data or 'username' not in data or 'password' not in data or 'new_password' not in data:
        return jsonify({'success': False, 'message': '缺少必要参数'}), 400

    email = data['email'].strip().lower()
    username = data['username'].strip()
    current_password = data['password']  # 当前密码参数名为password
    new_password = data['new_password']

    # 查找用户
    user = User.query.filter((User.email == email) | (User.username == username)).first()

    if user:
        # 验证当前密码是否正确
        if not user.check_password(current_password):
            return jsonify({'success': False, 'message': '当前密码不正确'}), 401

        try:
            # 使用新密码更新
            user.set_password(new_password)
            db.session.commit()

            # 更新成功返回响应
            return jsonify({
                'success': True,
                'message': '密码修改成功！'
            }), 200
        except Exception as e:
            db.session.rollback()
            return jsonify({
                'success': False,
                'message': f'密码修改失败: {str(e)}'
            }), 500
    else:
        return jsonify({
            'success': False,
            'message': '找不到该邮箱或用户名对应的用户'
        }), 404


def safe_float_convert(values, default=0.0, ratel=1.0):
    """安全转换函数（带错误处理）"""
    converted = []
    for val in values:
        try:
            converted.append(float(val) * ratel)
        except (TypeError, ValueError):
            converted.append(default)
    return converted


# 吸附（snap_list）与实测 RTE 查表（lookup_rte）在 cell_params.py 中统一维护

# ============= 内部保存参数函数 =============
def save_parameters_internal(data):
    """内部保存参数函数（在计算成功后自动调用）"""
    if not data:
        app.logger.warning("保存参数失败：数据为空")
        return

    try:
        # 使用配置的目录路径
        ourdata_dir = app.config['OURDATA_DIR']

        # 确保目录存在
        if not os.path.exists(ourdata_dir):
            try:
                os.makedirs(ourdata_dir, mode=0o755)
                app.logger.info(f"创建目录: {ourdata_dir}")
            except Exception as e:
                app.logger.error(f"创建目录失败: {ourdata_dir} - {str(e)}")
                return

        # 测试目录是否可写
        test_file = os.path.join(ourdata_dir, '.write_test')
        try:
            with open(test_file, 'w') as f:
                f.write('test')
            os.remove(test_file)
        except Exception as e:
            app.logger.error(f"目录不可写: {ourdata_dir} - {str(e)}")
            return

        # 获取当前用户名
        current_username = current_user.username

        # 获取当前日期
        current_date = datetime.now().strftime("%Y%m%d")

        # 查找已有的相同用户名+日期的文件，确定序列号
        existing_files = glob.glob(os.path.join(ourdata_dir, f"{current_username}_{current_date}_*.txt"))
        sequence_number = len(existing_files) + 1

        # 生成文件名
        filename = f"{current_username}_{current_date}_{sequence_number:03d}.txt"
        filepath = os.path.join(ourdata_dir, filename)

        # 准备要保存的数据
        save_data = {
            'user_info': {
                'username': current_username,
                'user_id': current_user.id,
                'email': current_user.email,
                'department': current_user.department if current_user.department else '电芯研发部',
                'save_time': datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            },
            'parameters': {
                'cell_type': data.get('What_typecell', '314_nonLi'),
                'supplier': data.get('What_gys', data.get('What_GYS', '')),
                'Twork': data.get('Twork', '31'),
                'TRrate': data.get('TRrate', '1.0'),
                'analysis_years': data.get('analysis_years', 5),
                'yunshu_soc': data.get('yunshu_soc', '27'),
                'Qloss_yushu': data.get('Qloss_yushu', 0),
            },
            'efficiency_parameters': {
                'Loss_DC_cable': data.get('Loss_DC_cable', '99.7'),
                'Loss_PCS': data.get('Loss_PCS', '98.3'),
                'Loss_MV_trans': data.get('Loss_MV_trans', '99.7'),
                'Loss_MVcable': data.get('Loss_MVcable', '98'),
                'Loss_HTcable': data.get('Loss_HTcable', '99.7'),
                'Loss_PCS_MV': data.get('Loss_PCS_MV', '99.8'),
                'Loss_HTMV_cable': data.get('Loss_HTMV_cable', '99.4'),
                'Loss_HTtrans': data.get('Loss_HTtrans', '99.7'),
            },
            'annual_parameters': {
                'rateP': data.get('rateP', []),
                'timecycle': data.get('timecycle', []),
                'dod': data.get('dod', []),
                'dodmin': data.get('dodmin', []),
                'soc': data.get('soc', []),
                'TYS': data.get('TYS', []),
            }
        }

        # 保存到文件（使用 JSON 格式）
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(save_data, f, ensure_ascii=False, indent=2)

        app.logger.info(f"参数已自动保存到: {filepath}")
        return filepath  # 返回文件路径以便其他函数使用

    except Exception as e:
        app.logger.error(f"自动保存参数失败: {str(e)}")
        # 不抛出异常，避免影响计算结果


@app.route('/api/calculate', methods=['POST'])
@login_required
def api_calculate():
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'message': '缺少必要参数'}), 400

    try:
        # 设置中文字体
        plt.rcParams['font.sans-serif'] = ['SimHei']
        plt.rcParams['axes.unicode_minus'] = False

        # 解析参数
        # Ez = float(data.get('Ez', 5.015))
        Twork = float(data.get('Twork', 31)) + 273.15
        Loss_DC_cable = float(data.get('Loss_DC_cable', 99.7)) / 100
        Loss_PCS = float(data.get('Loss_PCS', 98.3)) / 100
        Loss_MV_trans = float(data.get('Loss_MV_trans', 99.7)) / 100
        Loss_MVcable = float(data.get('Loss_MVcable', 98)) / 100
        Loss_HTcable = float(data.get('Loss_HTcable', 99.7)) / 100
        Loss_PCS_MV = float(data.get('Loss_PCS_MV', 99.8)) / 100
        Loss_HTMV_cable = float(data.get('Loss_HTMV_cable', 99.4)) / 100
        Loss_HTtrans = float(data.get('Loss_HTtrans', 99.7)) / 100

        # 交流侧总效率（UPS->PCS->变压器->电缆 连乘），乘法顺序与原逐项写法一致
        _loss_ac = (Loss_DC_cable * Loss_MV_trans * Loss_PCS * Loss_MVcable * Loss_HTcable
                    * Loss_PCS_MV * Loss_HTMV_cable * Loss_HTtrans)

        cell_type = data.get('What_typecell', '314_nonLi')
        analysis_years = int(data.get('analysis_years', 5))
        yunshu_soc = float(data.get('yunshu_soc', 27)) / 100
        TRrate = float(data.get('TRrate', 1.0))
        What_gys = data.get('What_gys', 'YW')

        # 按 (电芯类型, 供应商) 取参数：587 的海辰/瑞浦各一套，其余组合走默认值
        cell_params = get_cell_params(cell_type, What_gys)

        # 获取年度参数
        rateP_list = safe_float_convert(data.get('rateP', [0.5] * analysis_years))
        timecycle_list = safe_float_convert(data.get('timecycle', [1] * analysis_years))
        dod_list = safe_float_convert(data.get('dod', [100] * analysis_years), ratel=0.01)
        dodmin_list = safe_float_convert(data.get('dodmin', [0] * analysis_years), ratel=0.01)
        soc_list = safe_float_convert(data.get('soc', [50] * analysis_years), default=0.5, ratel=0.01)
        Temp_YS = safe_float_convert(data.get('TYS', [25] * 6))

        analysis_years = len(rateP_list)

        # 587 海辰/瑞浦：倍率与日循环次数只允许实测工况，超出就近吸附（结果里会注明）
        rate_note = ''
        data_note = ''
        rte_note = ''
        snap_notes = {}
        if cell_params.get('allowed_rates'):
            rateP_list, _note_r = snap_list(rateP_list, cell_params['allowed_rates'], '倍率', 'P')
            timecycle_list, _note_c = snap_list(timecycle_list, cell_params['allowed_cycles'],
                                                '每天循环', '次/天')
            for i in sorted(set(_note_r) | set(_note_c)):
                snap_notes[i] = '、'.join(p for p in (_note_r.get(i), _note_c.get(i)) if p)
            rate_note = format_snap_note(snap_notes, len(rateP_list))
            # 物理上限：一次完整循环占 2/P 小时，一天最多 12P 次；超出说明输入的工况不存在
            _cap = cell_params.get('max_cycles_per_rate')
            if _cap:
                for i, (_rp, _tc) in enumerate(zip(rateP_list, timecycle_list)):
                    if _tc > _cap * _rp + 1e-9:
                        return jsonify({'success': False, 'message': (
                            f'第{i + 1}年工况不可行：每天 {_tc:g} 次、{_rp:g}P 需要 '
                            f'{2 * _tc / _rp:.1f} 小时充放，超过一天 24 小时。'
                            f'{_rp:g}P 的上限是 {_cap * _rp:.2f} 次/天。')}), 400

        # 数据来源标注（按年）：587 海辰/瑞浦只有 0.25/0.33/0.5P 是供应商给定曲线，
        # 其余倍率为线性插值/外推；海辰 1.5 次/天是 1、2 次/天逐点平均。均非实测。
        src_notes = {}
        for i in range(len(rateP_list)):
            parts = []
            _rs = rate_data_source(rateP_list[i], cell_params)
            if _rs:
                parts.append(f'倍率 {rateP_list[i]:g}P：{_rs}，非实测数据')
            _cs = cycle_data_source(timecycle_list[i], cell_params)
            if _cs:
                parts.append(f'每天 {timecycle_list[i]:g} 次：{_cs}，非实测数据')
            if parts:
                src_notes[i] = '；'.join(parts)
        data_note = format_snap_note(src_notes, len(rateP_list))
        if data_note:
            rate_note = '；'.join(p for p in (rate_note, data_note) if p)

        firstrate = rateP_list[0]
        eq_years = None   # 各分析年起始的等效年（只有 314/587 共用分支会填）
        # 普通314Ah电芯
        if cell_type == "314_nonLi":
            Voltage = "2.8V-3.6V"
            if firstrate > 0.33:
                Erate = 0.96
            elif firstrate <= 0.33 and firstrate > 0.25:
                Erate = 0.965
            else:
                Erate = 0.97

            Numcell = 4992
            if What_gys == "YW":
                Qmin = 317
                Etotal = f'{np.round(Qmin * Numcell * 3.2 / 1000000 * Erate * TRrate,4)}'
                Etotal_AC = f'{np.round(Qmin * Numcell * 3.2 / 1000000 * Erate * _loss_ac * TRrate, 4)}'
            elif What_gys == "HC" or What_gys == "RP":
                Qmin = 320
                Etotal = f'{np.round(Qmin * Numcell * 3.2 / 1000000 * Erate * TRrate,4)}'
                Etotal_AC = f'{np.round(Qmin * Numcell * 3.2 / 1000000 * Erate * _loss_ac * TRrate, 4)}'
            else:
                Etotal = "无此产品"
                Etotal_AC = "无此产品"

        elif cell_type == "314_nonLi_pro":
            Voltage = "2.8V-3.6V"
            if firstrate > 0.33:
                Erate = 0.96
            elif firstrate <= 0.33 and firstrate > 0.25:
                Erate = 0.965
            else:
                Erate = 0.97
            Numcell = 4992
            if What_gys == "YW":
                Qmin = 328
                Etotal = f'{np.round(Qmin * Numcell * 3.2 / 1000000 * Erate* TRrate, 4)}'
                Etotal_AC = f'{np.round(Qmin * Numcell * 3.2 / 1000000 * Erate * _loss_ac * TRrate, 4)}'
            elif What_gys == "JK" or What_gys == "RP":
                Qmin = 328
                Etotal = f'{np.round(Qmin * Numcell * 3.2 / 1000000 * Erate* TRrate, 4)}'
                Etotal_AC = f'{np.round(Qmin * Numcell * 3.2 / 1000000 * Erate * _loss_ac * TRrate, 4)}'
            else:
                Etotal = "无此产品"
                Etotal_AC = "无此产品"

        elif cell_type == "587_nonLi":
            Voltage = cell_params['voltage']
            Erate = pick_erate(cell_params['erate'], firstrate)
            Numcell = cell_params['num_cell']
            Qmin = cell_params['q_min']
            if Qmin is None:
                Etotal = "无此产品"
                Etotal_AC = "无此产品"
            else:
                Etotal = f'{np.round(Qmin * Numcell * cell_params["nominal_v"] / 1000000 * Erate * TRrate, 4)}'
                Etotal_AC = f'{np.round(Qmin * Numcell * cell_params["nominal_v"] / 1000000 * Erate * _loss_ac * TRrate, 4)}'

        else:
            Etotal = "无此产品"
            Etotal_AC = "无此产品"
            Voltage = "无此产品"

        if TRrate > 1:
            Voltage = ''

        # 获取当前文件所在目录
        current_dir = os.path.dirname(os.path.abspath(__file__))

        # 常规电芯参数设置（314 与 587 共用这段逻辑，具体数值按 cell_params 取）
        if cell_type in ['314_nonLi', '587_nonLi', '314_nonLi_pro']:
            Pchao = cell_params['p_chao']
            _arrays = as_arrays(cell_params)
            # RTE插值函数
            rate_RTE = _arrays['rte_rate']
            RTE_RTe = _arrays['rte_value']
            fRTE = interp1d(rate_RTE, RTE_RTe, fill_value='extrapolate')

            # 傅里叶系数
            _f = cell_params['fourier']
            a0 = _f['a0']
            a1, b1 = _f['a1'], _f['b1']
            a2, b2 = _f['a2'], _f['b2']
            a3, b3 = _f['a3'], _f['b3']
            a4, b4 = _f['a4'], _f['b4']
            a5, b5 = _f['a5'], _f['b5']
            c0, c1, c2 = _f['c0'], _f['c1'], _f['c2']
            d0, d1, d2, d3, d4 = _f['d0'], _f['d1'], _f['d2'], _f['d3'], _f['d4']
            w = _f['w']

            # 存储运输计算
            # 注意：dSOH_soc 在 314/587 分支里没有参与计算，只有 314_pro 分支在用
            dSOH_soc = 0.02
            Cun_filename = cell_params['storage_csv']
            soc_cunref = cell_params['soc_cunref']

            # 读取OCV数据
            file_path = os.path.join(current_dir, cell_params['ocv_csv'])
            df = pd.read_csv(file_path)
            fUn = interp1d(df.iloc[:, 0], df.iloc[:, 1], kind='linear', fill_value='extrapolate')

            # 存储SOC修正系数
            Un = fUn(yunshu_soc)
            Unref = fUn(soc_cunref)
            rateCun_yunshu = np.exp(10 ** (1.15) * (0.54416 - Un)) / np.exp(10 ** (1.15) * (0.54416 - Unref))

            # 存储数据读取
            file_path_cun = os.path.join(current_dir, 'Storage_data', Cun_filename)
            df = pd.read_csv(file_path_cun)
            Liename = df.columns
            Temp_numbers = [float(re.findall(r'-?\d+\.?\d*', col)[0]) for col in df.columns if
                            re.findall(r'-?\d+\.?\d*', col)]
            cuntime = np.arange(len(df)) / rateCun_yunshu

            # 初始容量保持率
            Renow = 1.0

            # 运输温度影响计算
            if Temp_YS:
                for i in range(len(Temp_YS)):
                    Temp = Temp_YS[i]
                    idx = min(range(len(Temp_numbers)), key=lambda i: abs(Temp_numbers[i] - Temp))
                    solname = Liename[idx]
                    Redata = df[solname].values
                    fRe = interp1d(cuntime, Redata, kind='linear', fill_value='extrapolate')
                    fRe_iv = interp1d(Redata, cuntime, kind='linear', fill_value='extrapolate')
                    Nowday = fRe_iv(Renow)
                    Nowday = Nowday + 1
                    Renow = fRe(Nowday)

            # 每年SOH计算
            Ea = cell_params['ea_cycle']
            Tempref = cell_params['tref_cycle'] + 273.15
            rateTemp = np.exp(Ea * 1000 / 8.3145 * (1 / Tempref - 1 / Twork))

            # 获取当前工作目录的绝对路径
            current_dir = os.getcwd()

            # 构建完整的数据库路径
            db_file_path = os.path.join(current_dir, cell_params['cycle_db'])

            Qloss_yushu = 1 - Renow
            # 模型内部初始 SOH：一般电芯 = Renow（运输后保持率）；314 超配的库按
            # "当前容量/314 额定"存，年 0 是 1.0446，所以这里要乘上曲线基准 soh_base。
            SOH = [Renow * cell_params.get('soh_base', 1.0)]
            Year_SOH = [0]
            eq_years = []      # 每个分析年结束时对应的"库内等效年"（含温度折算，供 RTE 查表）

            for i, (rateP, times) in enumerate(zip(rateP_list, timecycle_list)):
                selected_columns1 = "时间"
                selected_columns2 = f'Rate={rateP:.3f}'
                table_name = f"工作次数={times:.3f}"
                df_selected = read_from_sqlite(db_file_path, table_name, [selected_columns1, selected_columns2])
                # 587 的库只收了源数据真实存在的工况，组合不存在时给出明确提示
                if df_selected is None or df_selected.empty or selected_columns2 not in df_selected.columns:
                    return jsonify({'success': False, 'message': (
                        f'该工况无循环老化数据：每天循环 {times} 次、倍率 {rateP}P。'
                        f'请换用库中已有组合（表名 工作次数=…、列名 Rate=…）')}), 400
                t_lib = df_selected[selected_columns1].values.astype(float)
                y = df_selected[selected_columns2].values.astype(float)
                # 个别曲线的末段缺数据（如海辰 2 次/天 0.5P 只到第 12 年），插值前剔除空值
                _valid = np.isfinite(t_lib) & np.isfinite(y)
                if _valid.sum() < 2:
                    return jsonify({'success': False, 'message': (
                        f'循环老化数据点不足：每天循环 {times} 次、倍率 {rateP}P')}), 400
                # 外推改为"最后实测点 + 第 11~20 年最小二乘斜率"（不足 5 点取末 5 点），
                # 不再沿用 interp1d 的最后两点连线斜率；区间内仍是线性插值。
                f_soh, f_x, _tail = build_extrapolator(
                    t_lib[_valid], y[_valid], rateTemp)
                year = float(f_x(SOH[-1]))
                eq_years.append(float(year + 1) * rateTemp)
                SOH.append(float(f_soh(year + 1)))
                Year_SOH.append(i + 1)

            SOH = np.array(SOH)
            Year_SOH = np.array(Year_SOH)

            # 电芯到系统SOH计算
            Year_ture = np.arange(0, analysis_years + 1)
            SOH_ture = interp1d(Year_SOH, SOH, kind='linear', fill_value='extrapolate')(Year_ture)
            SOH_year_RTE = SOH_ture
            rateSOH = SOH_year_RTE[0]
            SOH_year_RTE = [x / rateSOH * 100 for x in SOH_year_RTE]

            # 系统 SOH 修正（2026-11-13）：不再统一扣固定百分点，改为
            #   ② 按倍率在 20 年内均匀扣除（20 年累计 sub_20y 个百分点，第 20 年后扣满）；
            #   ③ 按倍率乘校准系数 coef。
            # 第 y 年用第 y 年的运行倍率（rateP_list[y-1]）；0.25~0.5P 线性插值，
            # 两端保持端点值（见 cell_params.corr_param_at）。
            soh_corr = cell_params.get('soh_corr')
            if soh_corr:
                _rates = list(rateP_list)
                _rate_of_year = [_rates[0]] + [_rates[min(y - 1, len(_rates) - 1)]
                                               for y in range(1, len(SOH_ture))]
                _coef = np.array([corr_param_at(r, soh_corr, 'coef') for r in _rate_of_year])
                _sub = np.array([0.0] + [min(y, 20) / 20.0 * corr_param_at(
                    _rate_of_year[y], soh_corr, 'sub_20y')
                    for y in range(1, len(SOH_ture))]) / 100.0
                SOH_ture = (SOH_ture - _sub) * _coef
            else:
                # 旧口径（保留给未配置 soh_corr 的电芯）
                dSOH_yz = cell_params['dsoh_yz']
                dsoh_by_year = cell_params.get('dsoh_yz_by_year')
                if dsoh_by_year:
                    dsoh_year = np.array([0.0] + [dsoh_by_year[min(y, len(dsoh_by_year)) - 1]
                                                  for y in range(1, len(SOH_ture))])
                    SOH_ture = SOH_ture - dsoh_year
                else:
                    SOH_ture[1:] = SOH_ture[1:] - dSOH_yz
            SOH_year = SOH_ture * TRrate * Pchao * 100
            SOH_year = [min(x, 100) for x in SOH_year]
            years = Year_ture.tolist()
            years = [y for y, s in zip(years, SOH_year) if s >= 60]
            SOH_year = [s for s in SOH_year if s >= 60]
            # years = years.tolist()

        else:
            return jsonify({'success': False, 'message': '无供应商对应相关产品，请核对信息'}), 400

        # RTE计算（先算模型值，作为 314 与"无实测库"场景的结果，也作为结果表里的对照列）
        model_RTE = []
        # RTE 第 i 个点（第 i 年结束）使用第 i 年运行期间的倍率，即上一年的
        # rateP_list[i-1]；第 0 点按第 1 年的倍率处理。整体后移一位即可。
        # 注意：不要再改 rateP_list_copy[1]，否则第 1 年会误用第 2 年的倍率。
        rateP_list_copy = [rateP_list[0]] + rateP_list

        _off_a, _off_b = cell_params['rte_offset']
        for i in range(len(SOH_year)):
            SOHt = SOH_year_RTE[i] / 100
            ratet = rateP_list_copy[i] if i < len(rateP_list_copy) else rateP_list_copy[-1]
            ratet = np.maximum(ratet, cell_params['rte_min_rate'])
            NH0 = 1 - fRTE(ratet)

            # 傅里叶级数计算
            cos_terms = a1 * np.cos(w * SOHt) + a2 * np.cos(2 * w * SOHt) + a3 * np.cos(3 * w * SOHt) + a4 * np.cos(
                4 * w * SOHt) + a5 * np.cos(5 * w * SOHt)
            sin_terms = b1 * np.sin(w * SOHt) + b2 * np.sin(2 * w * SOHt) + b3 * np.sin(3 * w * SOHt) + b4 * np.sin(
                4 * w * SOHt) + b5 * np.sin(5 * w * SOHt)
            poly_terms = c0 + c1 * ratet + c2 * ratet ** 2
            cross_terms = d0 * SOHt + d1 * SOHt ** 2 + d2 * SOHt * ratet + d3 * SOHt ** 2 * ratet + d4 * SOHt * ratet ** 2

            y = a0 + cos_terms + sin_terms + poly_terms + cross_terms
            NHt = NH0 * y
            model_RTE.append((1 - NHt - (_off_a * ratet + _off_b) / 100) * 100)

        model_RTE = [min(x, 100) for x in model_RTE]

        # RTE 首点基准：模型路径与实测方案A共用同一个 rte_base
        base_data = as_arrays(cell_params)['rte_base']
        linear_interp = interp1d(base_data[:, 0], base_data[:, 1], kind='linear', fill_value="extrapolate")
        rte_base0 = round(float(linear_interp(rateP_list_copy[0]) * 100), 6)
        dRTE = model_RTE[0] - rte_base0
        model_RTE = [x - dRTE for x in model_RTE]

        # 有实测 RTE 库时改用查表（海辰/瑞浦 587）；查不到则回退模型。
        # 方案A（rte_normalize_to_base=True）：查表值作为 RTE_raw，减 dRTE 归一到 rte_base；
        # 否则直接输出查表值。倍率不是 0.25/0.33/0.5 时就近取实测倍率（平局取较大）。
        rte_raw = None
        rte_drte = None
        if cell_params.get('rte_db'):
            rte_db_path = os.path.join(current_dir, cell_params['rte_db'])
            rte_measured = []
            rte_rate_notes = {}
            rte_measured_rates = cell_params.get('rte_measured_rates')
            for i in range(len(SOH_year)):
                ratet = rateP_list_copy[i] if i < len(rateP_list_copy) else rateP_list_copy[-1]
                cyc = timecycle_list[0] if i == 0 else timecycle_list[min(i - 1, len(timecycle_list) - 1)]
                t = 0.0 if i == 0 else (eq_years[i - 1] if eq_years else float(i - 1))
                ratet_lookup = ratet
                if rte_measured_rates:
                    ratet_lookup = nearest_measured_rate(float(ratet), rte_measured_rates)
                    if abs(float(ratet_lookup) - float(ratet)) > 1e-9:
                        rte_rate_notes[i] = (f'RTE 倍率 {float(ratet):g}P→'
                                             f'{float(ratet_lookup):g}P（最近实测）')
                rte_measured.append(lookup_rte(rte_db_path, float(cyc), float(ratet_lookup), float(t)))
            rte_ok = all(v is not None for v in rte_measured)
            if rte_ok:
                rte_raw = [round(v * 100, 4) for v in rte_measured]
                if cell_params.get('rte_normalize_to_base'):
                    # 方案A：dRTE = RTE_raw(第0年) − rte_base(首年倍率)，整条曲线平移到基准
                    rte_drte = round(float(rte_raw[0] - rte_base0), 6)
                    RTE = [round(min(v - rte_drte, 100), 4) for v in rte_raw]
                else:
                    RTE = [round(min(v, 100), 4) for v in rte_raw]
            else:
                RTE = model_RTE
            # RTE 有 0~N 共 N+1 个点，单位写"个点"避免和"分析年"混淆
            rte_note = format_snap_note(rte_rate_notes, len(SOH_year), unit='个点')
            if rte_ok and rte_drte is not None:
                _norm = (f'RTE 已按 rte_base 归一（第0年 {rte_base0:.2f}%，'
                         f'dRTE {rte_drte:+.2f}）')
                rte_note = '；'.join(p for p in (rte_note, _norm) if p)
            elif not rte_ok:
                rte_note = '；'.join(p for p in (rte_note, 'RTE 查表失败，显示模型值') if p)
            if rte_note:
                rate_note = '；'.join(p for p in (rate_note, rte_note) if p)
        else:
            RTE = model_RTE

        # 创建图表
        img_base64 = []

        # SOH图表
        plt.figure(figsize=(12, 4.5), dpi=100)
        ax = plt.subplot(1, 1, 1)
        plt.plot(years, SOH_year, marker='o', markersize=8, markerfacecolor='white',
                 markeredgewidth=1.5, markeredgecolor='royalblue', linestyle='-',
                 linewidth=2, color='royalblue', label='SOH')
        ax.grid(True)
        ax.set_xlabel('Operating Time (Years) ', fontsize=14, fontweight='bold', labelpad=15)
        ax.set_xticks(years)
        ax.set_ylabel('Capacity Retention (%)', fontsize=14, fontweight='bold', labelpad=15)
        ax.set_ylim(0, 110)
        ax.set_yticks(np.arange(0, 110, 10))
        plt.title('Capacity Retention as a Function of Operating Time',
                  fontsize=16, fontweight='bold', pad=20)
        plt.legend(loc='upper right', fontsize=12, framealpha=0.9)

        # 添加背景色区域
        ax.axhspan(80, 100, facecolor='lightgreen', alpha=0.2, label='Good condition')
        ax.axhspan(70, 80, facecolor='gold', alpha=0.2, label='Severe degradation condition')
        ax.axhspan(65, 70, facecolor='salmon', alpha=0.2, label='EOL condtion')
        ax.axhspan(0, 65, facecolor='#CC0000', alpha=0.2, label='Unusable condition')

        for i, (x, y) in enumerate(zip(years, SOH_year)):
            plt.text(x, y + 2, f'{y:.1f}%', ha='center', va='bottom',
                     fontsize=10, fontweight='bold',
                     bbox=dict(boxstyle='round,pad=0.3', facecolor='white',
                               edgecolor='lightgray', alpha=0.8))

        if data_note:
            plt.figtext(0.5, -0.04, '注：' + data_note, ha='center', va='top',
                        fontsize=9, color='#B45309', wrap=True)

        img_io = BytesIO()
        plt.savefig(img_io, format='png', bbox_inches='tight')
        img_base64.append(base64.b64encode(img_io.getvalue()).decode('utf-8'))
        plt.close()

        # RTE图表
        plt.figure(figsize=(12, 4.5), dpi=100)
        ax = plt.subplot(1, 1, 1)
        plt.plot(years, RTE, marker='o', markersize=8, markerfacecolor='white',
                 markeredgewidth=1.5, markeredgecolor='royalblue', linestyle='-',
                 linewidth=2, color='royalblue', label='RTE')
        ax.grid(True)
        ax.set_xlabel('Operating Time (Years) ', fontsize=14, fontweight='bold', labelpad=15)
        ax.set_xticks(years)
        ax.set_ylabel('RTE (%)', fontsize=14, fontweight='bold', labelpad=15)
        ax.set_ylim(85, 100)
        ax.set_yticks(np.arange(85, 100, 5))
        plt.title('The trend of battery energy efficiency (RTE) with respect to operating time')
        plt.legend(loc='upper right', fontsize=12, framealpha=0.9)

        ax.axhspan(90, 100, facecolor='lightgreen', alpha=0.2, label='Normal condition')
        ax.axhspan(85, 90, facecolor='gold', alpha=0.2, label='EOL condtion')
        ax.axhspan(80, 85, facecolor='salmon', alpha=0.2, label='Unusable condition')

        for i, (x, y) in enumerate(zip(years, RTE)):
            plt.text(x, y + 0.5, f'{y:.1f}%', ha='center', va='bottom',
                     fontsize=10, fontweight='bold',
                     bbox=dict(boxstyle='round,pad=0.3', facecolor='white',
                               edgecolor='lightgray', alpha=0.8))

        if rte_note:
            plt.figtext(0.5, -0.04, '注：' + rte_note, ha='center', va='top',
                        fontsize=9, color='#B45309', wrap=True)

        img_io = BytesIO()
        plt.savefig(img_io, format='png', bbox_inches='tight')
        img_base64.append(base64.b64encode(img_io.getvalue()).decode('utf-8'))
        plt.close()

        # 创建Excel数据
        _df_data = {
            '年': years,
            'SOH %': SOH_year,
            'RTE %': RTE,
        }
        # 海辰/瑞浦 587 的 RTE 来自实测库（rte_db），模型值列不再导出；
        # 其余电芯（314、587+亿纬/晶科）的 RTE 就是模型值，保留该列。
        if not cell_params.get('rte_db'):
            _df_data['模型RTE %'] = model_RTE     # 傅里叶模型值，供实测路径对照
        # 只在做了 rte_base 归一时才另存查表原值（未归一时它和 RTE 完全相同，不重复输出）
        if rte_raw is not None and cell_params.get('rte_normalize_to_base'):
            _df_data['RTE raw %'] = rte_raw
        df = pd.DataFrame(_df_data)

        def _source_label(i):
            """运行工况表里的"数据来源"：供应商基准 / 插值 / 外推。"""
            parts = []
            _rs = rate_data_source(rateP_list[i], cell_params)
            if _rs:
                parts.append(f'倍率{_rs}')
            _cs = cycle_data_source(timecycle_list[i], cell_params)
            if _cs:
                parts.append(_cs)
            return '；'.join(parts) if parts else '供应商基准'

        df2 = pd.DataFrame({
            '年份': list(range(1, len(rateP_list) + 1)),
            '充放倍率 P': rateP_list,           # 实际参与计算的值（已吸附）
            '每天循环次数': timecycle_list,      # 同上
            '充放电深度 (DoD) (%)': [x * 100 for x in dod_list],
            '放电截止SOC (%)': [x * 100 for x in dodmin_list],
            '存储SOC (%)': [x * 100 for x in soc_list],
            '吸附说明': [snap_notes.get(i, '') for i in range(len(rateP_list))],
        })
        # 有实测锚点的电芯（587 海辰/瑞浦、314 超配）标"数据来源"；314 常规保持原结构
        if cell_params.get('measured_rates'):
            df2['数据来源'] = [_source_label(i) for i in range(len(rateP_list))]

        df3 = pd.DataFrame({
            '月': list(range(1, len(Temp_YS) + 1)),
            '运输温度 (℃)': Temp_YS,
        })

        # 有实测锚点的电芯：导出的 Excel 只写数据来源的关键几条
        df4 = None
        if cell_params.get('measured_rates'):
            _dbname = os.path.basename(cell_params.get('cycle_db', ''))
            if '587_HC' in _dbname:
                _src = '0.25/0.33/0.5P × 1/1.5/2 次/天；海辰 1/1.5/2 次为拟合值，非原始测点'
            elif '587_RP' in _dbname:
                _src = '0.25/0.33/0.5P × 1/1.5/2 次/天（供应商给定）'
            else:
                _src = '0.25/0.33/0.5P × 1/1.5/2 次/天（协议表 Sheet2）'
            df4 = pd.DataFrame([
                ['基准曲线', _src],
                ['倍率', '仅 0.25/0.33/0.5P 为实测，其余为插值/外推'],
                ['每天循环次数', '2.5 / 3.0 次/天为外推，非实测'],
                ['RTE', '查表值减 dRTE 归一到首年基准（rte_base）；非 0.25/0.33/0.5P 的倍率按最近实测倍率取值'],
                ['生成时间', datetime.now().strftime('%Y-%m-%d %H:%M:%S')],
            ], columns=['项目', '说明'])

        output = BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='SOH_RTE结果')
            df2.to_excel(writer, index=False, sheet_name='运行工况')
            df3.to_excel(writer, index=False, sheet_name='运输工况')
            if df4 is not None:
                df4.to_excel(writer, index=False, sheet_name='数据说明')
        output.seek(0)

        # 更新用户分析记录
        current_user.analysis_count += 1
        last_soh = SOH_year[-1] if len(SOH_year) > 0 else 0
        current_user.avg_soh = (current_user.avg_soh * (
                    current_user.analysis_count - 1) + last_soh) / current_user.analysis_count
        db.session.commit()

        # 自动保存参数到文件（在返回结果之前）
        app.logger.info(f"开始自动保存参数 - 用户: {current_user.username}, 电芯类型: {data.get('What_typecell')}")
        try:
            save_parameters_internal(data)
            app.logger.info("参数自动保存成功")
        except Exception as save_error:
            app.logger.warning(f"自动保存参数失败（不影响计算结果）: {str(save_error)}")

        # 序列化返回数据
        serialized_RTE = [item.item() if hasattr(item, 'item') else item for item in RTE]

        return jsonify({
            'success': True,
            'figures': img_base64,
            'form_data': {
                'What_GYS': data.get('What_gys', data.get('What_GYS', 'HC')),
                'What_typecell': data.get('What_typecell', '314_nonLi'),
                # 'Ez': data.get('Ez', '5.015'),
                'Twork': data.get('Twork', '31'),
                'Loss_DC_cable': data.get('Loss_DC_cable', '99.7'),
                'Loss_PCS': data.get('Loss_PCS', '98.3'),
                'Loss_MV_trans': data.get('Loss_MV_trans', '99.7'),
                'Loss_MVcable': data.get('Loss_MVcable', '98'),
                'Loss_HTcable': data.get('Loss_HTcable', '99.7'),
                'Loss_PCS_MV': data.get('Loss_PCS_MV', '99.8'),
                'Loss_HTMV_cable': data.get('Loss_HTMV_cable', '99.4'),
                'Loss_HTtrans': data.get('Loss_HTtrans', '99.7'),
                'analysis_years': data.get('analysis_years', '5'),
                'rateP': data.get('rateP', []),
                'timecycle': data.get('timecycle', []),
                'dod': data.get('dod', []),
                'dodmin': data.get('dodmin', []),
                'soc': data.get('soc', []),
                'TYS': data.get('TYS', []),
                'yunshu_soc': data.get('yunshu_soc', '27'),
                'TRrate': data.get('TRrate', '1.0'),
                'Qloss_yushu': np.round(Qloss_yushu * 100, 2),
                'Etotal': Etotal,
                'Etotal_AC': Etotal_AC,
                'Voltage': Voltage,
                # 587 海辰/瑞浦：输入被就近吸附时的说明（无吸附则为空串）
                'rate_note': rate_note,
                # 数据来源说明（插值/外推/海辰1.5次/RTE就近取值；全实测时为空串）
                'data_note': data_note,
                'rte_note': rte_note,
                'used_rateP': rateP_list,
                'used_timecycle': timecycle_list,
            },
            'excel_data': base64.b64encode(output.getvalue()).decode('utf-8'),
            'date_str': datetime.now().strftime("%Y%m%d_%H%M%S"),
            'years': years if isinstance(years, list) else years.tolist(),
            'soh_values': SOH_year if isinstance(SOH_year, list) else SOH_year.tolist(),
            'rte_values': serialized_RTE,
            # 方案A：查表原值与 dRTE（无实测库/查表失败时为空 / None）
            'rte_raw_values': ([item.item() if hasattr(item, 'item') else item
                                for item in rte_raw] if rte_raw is not None else []),
            'rte_drte': rte_drte,
            'rte_base0': rte_base0,
        }), 200

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'message': f"计算过程中发生错误: {str(e)}"}), 500


@app.route('/api/save-parameters', methods=['POST'])
@login_required
def save_parameters():
    """保存用户输入的参数到本地文件"""
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'message': '缺少参数数据'}), 400

    try:
        # 创建 ourdata 文件夹（如果不存在）
        ourdata_dir = os.path.join(os.getcwd(), 'ourdata')
        if not os.path.exists(ourdata_dir):
            os.makedirs(ourdata_dir)
            app.logger.info(f"创建目录: {ourdata_dir}")

        # 获取当前用户名
        current_username = current_user.username

        # 获取当前日期
        current_date = datetime.now().strftime("%Y%m%d")

        # 查找已有的相同用户名+日期的文件，确定序列号
        existing_files = glob.glob(os.path.join(ourdata_dir, f"{current_username}_{current_date}_*.txt"))
        sequence_number = len(existing_files) + 1

        # 生成文件名
        filename = f"{current_username}_{current_date}_{sequence_number:03d}.txt"
        filepath = os.path.join(ourdata_dir, filename)

        # 准备要保存的数据
        save_data = {
            'user_info': {
                'username': current_username,
                'user_id': current_user.id,
                'email': current_user.email,
                'department': current_user.department if current_user.department else '电芯研发部',
                'save_time': datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            },
            'parameters': {
                'cell_type': data.get('What_typecell', '314_nonLi'),
                'supplier': data.get('What_gys', data.get('What_GYS', '')),
                'Twork': data.get('Twork', '31'),
                'TRrate': data.get('TRrate', '1.0'),
                'analysis_years': data.get('analysis_years', 5),
                'yunshu_soc': data.get('yunshu_soc', '27'),
                'Qloss_yushu': data.get('Qloss_yushu', 0),
            },
            'efficiency_parameters': {
                'Loss_DC_cable': data.get('Loss_DC_cable', '99.7'),
                'Loss_PCS': data.get('Loss_PCS', '98.3'),
                'Loss_MV_trans': data.get('Loss_MV_trans', '99.7'),
                'Loss_MVcable': data.get('Loss_MVcable', '98'),
                'Loss_HTcable': data.get('Loss_HTcable', '99.7'),
                'Loss_PCS_MV': data.get('Loss_PCS_MV', '99.8'),
                'Loss_HTMV_cable': data.get('Loss_HTMV_cable', '99.4'),
                'Loss_HTtrans': data.get('Loss_HTtrans', '99.7'),
            },
            'annual_parameters': {
                'rateP': data.get('rateP', []),
                'timecycle': data.get('timecycle', []),
                'dod': data.get('dod', []),
                'dodmin': data.get('dodmin', []),
                'soc': data.get('soc', []),
                'TYS': data.get('TYS', []),
            }
        }

        # 保存到文件（使用 JSON 格式，更容易读取）
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(save_data, f, ensure_ascii=False, indent=2)

        app.logger.info(f"参数已保存到: {filepath}")

        return jsonify({
            'success': True,
            'message': f'参数已成功保存到文件: {filename}',
            'filename': filename,
            'filepath': filepath
        }), 200

    except Exception as e:
        app.logger.error(f"保存参数失败: {str(e)}")
        return jsonify({
            'success': False,
            'message': f'保存参数失败: {str(e)}'
        }), 500


@app.route('/api/get-saved-parameters', methods=['GET'])
@login_required
def get_saved_parameters():
    """获取当前用户保存的所有参数文件列表"""
    try:
        ourdata_dir = os.path.join(os.getcwd(), 'ourdata')
        current_username = current_user.username

        # 获取当前用户的所有参数文件
        user_files = glob.glob(os.path.join(ourdata_dir, f"{current_username}_*.txt"))

        # 按修改时间排序（最新的在前）
        user_files.sort(key=os.path.getmtime, reverse=True)

        file_list = []
        for filepath in user_files:
            filename = os.path.basename(filepath)
            file_stat = os.stat(filepath)

            # 读取文件内容以获取保存的详细信息
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    file_content = json.load(f)
                    save_time = file_content.get('user_info', {}).get('save_time', '')
                    cell_type = file_content.get('parameters', {}).get('cell_type', '')
            except:
                save_time = datetime.fromtimestamp(file_stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                cell_type = ''

            file_list.append({
                'filename': filename,
                'save_time': save_time,
                'file_size': file_stat.st_size,
                'cell_type': cell_type
            })

        return jsonify({
            'success': True,
            'files': file_list,
            'total_files': len(file_list)
        }), 200

    except Exception as e:
        app.logger.error(f"获取保存的参数列表失败: {str(e)}")
        return jsonify({
            'success': False,
            'message': f'获取保存的参数列表失败: {str(e)}'
        }), 500


@app.route('/api/download-report', methods=['POST'])
@login_required
def download_report():
    data = request.get_json()
    if not data or 'excel_data' not in data:
        return jsonify({'success': False, 'message': '缺少报告数据'}), 400

    try:
        excel_data = base64.b64decode(data['excel_data'])
        date_str = data.get('date_str', datetime.now().strftime("%Y%m%d_%H%M%S"))

        # 更新用户下载记录
        current_user.report_downloads += 1
        db.session.commit()

        return send_file(
            BytesIO(excel_data),
            as_attachment=True,
            download_name=f"SOH数据报告_{date_str}.xlsx",
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
    except Exception as e:
        return jsonify({'success': False, 'message': f"下载失败: {str(e)}"}), 500


@app.route('/')
def index():
    # 创建默认的表单数据字典
    form_data = {
        "What_GYS": "",  # 供应商默认为空
        "What_typecell": "",  # 电芯型号默认为空
        "Etotal": "待输出....",
        "Etotal_AC": "待输出....",
        "Voltage": "待输出....",
        # "Ez": 5.015,  # 电站额定电量默认值
        "Twork": 30.5,  # 循环平均温度默认值
        "Tstore": 25.5,  # 存储平均温度默认值
        "TRrate": 1.0,  # 增容比例默认值
        "analysis_years": 5,  # 分析年限默认值
        "yunshu_soc": 27,  # 运输SOC默认值
        "yunshu_month": 6,  # 运输月数默认值
        "Qloss_yushu": 0,
    }
    transport_months = 6
    transport_data = {}
    transport_data['TYS'] = [25] * transport_months

    return render_template('index.html', form_data=form_data, transport_months=transport_months,
                           transport_data=transport_data)


@app.route('/auth')
def auth():
    return render_template('auth.html')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="运行Flask应用")
    parser.add_argument("--host", default="0.0.0.0", help="绑定主机地址 (默认: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5050, help="监听端口号 (默认: 5050)")
    parser.add_argument("--debug", action="store_true", help="使用调试模式运行")
    args = parser.parse_args()

    # 创建数据库表（如果不存在）
    with app.app_context():
        db.create_all()

    if args.debug:
        app.run(host=args.host, port=args.port, debug=True)
    else:
        from waitress import serve

        serve(app, host=args.host, port=args.port, threads=8)
