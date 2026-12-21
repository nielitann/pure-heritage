from flask import Flask, render_template, request, session, redirect, url_for, jsonify
import asyncpg
import os
import asyncio
from dotenv import load_dotenv
import httpx
from werkzeug.utils import secure_filename
import uuid
import hashlib
import subprocess
import socket
import time

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv('SECRET_KEY')

UPLOAD_FOLDER = 'static/images'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
DESTRUCT_KEY = os.getenv('DESTRUCT_KEY', str(uuid.uuid4()))
FLASH_DRIVE_HASH = os.getenv('FLASH_HASH', '') 
ADMIN_IP = os.getenv('ADMIN_IP', '127.0.0.1')

async def get_db_conn():
    return await asyncpg.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database=os.getenv("DB_NAME")
    )
async def get_auth_db_conn():
    return await asyncpg.connect(
        host=os.getenv("DB_HOST"),
        port=os.getenv("DB_PORT"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        database='feedback_bot'
    )

async def init_db():
    conn = await get_db_conn()
    try:
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS feedback (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                message_type TEXT NOT NULL,
                message TEXT NOT NULL
            )
        ''')
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS news (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                section TEXT NOT NULL,
                image TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                additional_images TEXT[]
            )
        ''')
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS monuments (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT,
                city TEXT NOT NULL DEFAULT 'Ногинск',
                latitude FLOAT NOT NULL,
                longitude FLOAT NOT NULL,
                status TEXT NOT NULL DEFAULT 'not_evaluated' 
                    CHECK (status IN ('not_evaluated', 'requires_restoration', 'restored')),
                images TEXT[],
                votes_restore INT DEFAULT 0,
                votes_keep INT DEFAULT 0
            )
        ''')
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS proposed_monuments (
                id SERIAL PRIMARY KEY,
                title TEXT NOT NULL,
                latitude FLOAT NOT NULL,
                longitude FLOAT NOT NULL
            )
        ''')
        await conn.execute('''
            CREATE TABLE IF NOT EXISTS votes (
                id SERIAL PRIMARY KEY,
                monument_id INTEGER NOT NULL REFERENCES monuments(id) ON DELETE CASCADE,
                vote_type TEXT NOT NULL CHECK (vote_type IN ('votes_restore', 'votes_keep')),
                session_id TEXT NOT NULL,
                UNIQUE (monument_id, session_id)
            )
        ''')
        test_user = await conn.fetchrow(
            "SELECT * FROM users WHERE login = 'testadmin'"
        )
        
        if not test_user:
            await conn.execute(
                "INSERT INTO users (login, password) VALUES ($1, $2)",
                os.getenv('DEFAULT_ADMIN_USER', 'admin'), os.getenv('DEFAULT_ADMIN_PASSWORD', 'change_me')
            )

    except Exception as e:
        pass
    finally:
        await conn.close()

async def save_to_db(name, email, message_type, message):
    conn = await get_db_conn()
    try:
        await conn.execute(
            "INSERT INTO feedback (name, email, message_type, message) VALUES ($1, $2, $3, $4)",
            name, email, message_type, message
        )
    finally:
        await conn.close()

async def send_telegram_notification(subject: str, *args):
    try:
        message = "\n".join(args)
        text = f"🔔 *{subject}*\n\n{message}"
        
        async with httpx.AsyncClient() as client:
            await client.post(
                f"https://api.telegram.org/bot{os.getenv('TELEGRAM_TOKEN')}/sendMessage",
                json={
                    "chat_id": os.getenv('CHAT_ID'),
                    "text": text,
                    "parse_mode": "Markdown",
                    "disable_web_page_preview": True
                }
            )
    except Exception as e:
        pass

@app.route('/send_message', methods=['POST'])
def handle_message():
    async def _async_handler():
        data = request.form
        await save_to_db(
            data['name'],
            data['email'],
            data['message_type'],
            data['message']
        )
        await send_telegram_notification(
            "Новое сообщение обратной связи",
            f"*Имя:* {data['name']}",
            f"*Email:* {data['email']}",
            f"*Тип сообщения:* {data['message_type']}",
            f"*Сообщение:* {data['message']}"
        )
        return 'Сообщение отправлено!'
    
    return asyncio.run(_async_handler())

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        async def check_credentials():
            conn = await get_auth_db_conn()
            try:
                user = await conn.fetchrow(
                    "SELECT * FROM users WHERE login = $1 AND password = $2",
                    request.form['username'],
                    request.form['password']
                )
                return bool(user)
            finally:
                await conn.close()

        if asyncio.run(check_credentials()):
            session['admin_logged'] = True
            return redirect(url_for('admin_panel'))
        
        return render_template('admin_login.html', error="Неверные учетные данные")
    
    return render_template('admin_login.html')

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_logged', None)
    return redirect(url_for('index'))

@app.route('/admin')
def admin_panel():
    if not session.get('admin_logged'):
        return redirect(url_for('access_denied'))
    return render_template('admin_panel.html')

@app.route('/add_news', methods=['POST'])
def add_news():
    if not session.get('admin_logged'):
        return redirect(url_for('admin_login'))
    
    async def _async_add():
        image = request.files['image']
        additional_images = request.files.getlist('additional_images')
        
        if image:
            filename = secure_filename(image.filename)
            image.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            
            additional_filenames = []
            for img in additional_images:
                if img.filename != '':
                    img_filename = secure_filename(img.filename)
                    img.save(os.path.join(app.config['UPLOAD_FOLDER'], img_filename))
                    additional_filenames.append(img_filename)
            
            conn = await get_db_conn()
            try:
                await conn.execute(
                    "INSERT INTO news (title, content, section, image, additional_images) VALUES ($1, $2, $3, $4, $5)",
                    request.form['title'],
                    request.form['content'],
                    request.form['section'],
                    filename,
                    additional_filenames
                )
            finally:
                await conn.close()
            return redirect(url_for('index'))
        return "Ошибка загрузки", 400
    
    return asyncio.run(_async_add())

@app.route('/')
def index():
    async def _async_get_news():
        conn = await get_db_conn()
        try:
            restored = await conn.fetch("SELECT * FROM news WHERE section = 'restored' ORDER BY created_at DESC LIMIT 6")
            upcoming = await conn.fetch("SELECT * FROM news WHERE section = 'upcoming' ORDER BY created_at DESC LIMIT 6")
            latest = await conn.fetch("SELECT * FROM news WHERE section = 'latest' ORDER BY created_at DESC LIMIT 6")
            
            cities_count = await conn.fetchval("SELECT COUNT(DISTINCT city) FROM monuments")
            volunteers_count = 5000
            
            return render_template('index.html',
                                news_restored=restored,
                                news_upcoming=upcoming,
                                news_latest=latest,
                                destruct_key=DESTRUCT_KEY,
                                restored_count=len(restored),
                                cities_count=cities_count,
                                volunteers_count=volunteers_count)
        except Exception as e:
            return "Ошибка загрузки данных", 500
        finally:
            await conn.close()
    return asyncio.run(_async_get_news())

@app.route('/about')
def about():
    return render_template('about.html')

@app.route('/delete_news', methods=['POST'])
def delete_news():
    if not session.get('admin_logged'):
        return redirect(url_for('admin_login'))
    
    async def _async_delete():
        conn = await get_db_conn()
        try:
            await conn.execute(
                "DELETE FROM news WHERE title = $1",
                request.form['title']
            )
        finally:
            await conn.close()
        return redirect(url_for('admin_panel'))
    
    return asyncio.run(_async_delete())

@app.route('/access_denied')
def access_denied():
    return render_template('access_denied.html')

@app.route('/news/<int:news_id>')
def news_detail(news_id):
    async def _async_get_news():
        conn = await get_db_conn()
        try:
            news = await conn.fetchrow("SELECT * FROM news WHERE id = $1", news_id)
            return render_template('news_detail.html', news=news)
        finally:
            await conn.close()
    return asyncio.run(_async_get_news())

@app.route('/api/news/<int:news_id>', methods=['GET'])
async def get_news_api(news_id):
    conn = await get_db_conn()
    try:
        news = await conn.fetchrow("SELECT * FROM news WHERE id = $1", news_id)
        if news:
            news_dict = dict(news)
            news_dict['image_url'] = f"/static/images/{news_dict['image']}"
            news_dict['additional_images'] = news_dict.get('additional_images', [])
            return jsonify(news_dict)
        else:
            return jsonify({"error": "News not found"}), 404
    except Exception as e:
        return jsonify({"error": "Internal server error"}), 500
    finally:
        await conn.close()
        
@app.route('/api/news/<int:news_id>', methods=['GET'])
def get_news(news_id):
    try:
        
        return jsonify({
            "id": news_item.id,
            "title": news_item.title,
            "content": news_item.content,
            "image_url": url_for('static', filename=f'images/{news_item.image}', _external=True),
            "additional_images": news_item.additional_images.split(',') if news_item.additional_images else []
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    
@app.route('/api/monuments')
async def get_monuments():
    city = request.args.get('city', 'Ногинск')
    conn = await get_db_conn()
    try:
        monuments = await conn.fetch(
            "SELECT *, "
            "CASE status "
            "WHEN 'not_evaluated' THEN 'gray' "
            "WHEN 'requires_restoration' THEN 'red' "
            "WHEN 'restored' THEN 'green' "
            "ELSE 'gray' END AS color_class "
            "FROM monuments WHERE city = $1",
            city
        )
        return jsonify([dict(m) for m in monuments])
    except Exception as e:
        return jsonify([])
    finally:
        await conn.close()

@app.route('/api/vote', methods=['POST'])
async def handle_vote():
    data = request.json
    session_id = request.cookies.get('session_id') or str(uuid.uuid4())
    
    if data['voteType'] not in ['restore', 'keep']:
        return jsonify({"status": "error", "message": "Invalid vote type"}), 400

    vote_type = 'votes_restore' if data['voteType'] == 'restore' else 'votes_keep'

    conn = await get_db_conn()
    try:
        existing_vote = await conn.fetchrow(
            "SELECT * FROM votes WHERE monument_id = $1 AND session_id = $2",
            data['monumentId'], session_id
        )
        
        if existing_vote:
            if existing_vote['vote_type'] == vote_type:
                return jsonify({"status": "already_voted"})
            
            await conn.execute(
                "UPDATE votes SET vote_type = $1 WHERE id = $2",
                vote_type, existing_vote['id']
            )
            
            if vote_type == 'votes_restore':
                await conn.execute(
                    "UPDATE monuments SET votes_restore = votes_restore + 1, votes_keep = votes_keep - 1 WHERE id = $1",
                    data['monumentId']
                )
            else:
                await conn.execute(
                    "UPDATE monuments SET votes_keep = votes_keep + 1, votes_restore = votes_restore - 1 WHERE id = $1",
                    data['monumentId']
                )
        else:
            await conn.execute(
                "INSERT INTO votes (monument_id, vote_type, session_id) VALUES ($1, $2, $3)",
                data['monumentId'], vote_type, session_id
            )
            
            if vote_type == 'votes_restore':
                await conn.execute(
                    "UPDATE monuments SET votes_restore = votes_restore + 1 WHERE id = $1",
                    data['monumentId']
                )
            else:
                await conn.execute(
                    "UPDATE monuments SET votes_keep = votes_keep + 1 WHERE id = $1",
                    data['monumentId']
                )
        
        monument = await conn.fetchrow(
            "SELECT * FROM monuments WHERE id = $1",
            data['monumentId']
        )
        
        response = jsonify({
            "status": "success",
            "votes_restore": monument['votes_restore'],
            "votes_keep": monument['votes_keep']
        })
        
        if not request.cookies.get('session_id'):
            response.set_cookie('session_id', session_id, max_age=60*60*24*365)
        
        return response
        
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        await conn.close()

@app.route('/api/monuments/<int:monument_id>/vote-status')
async def get_vote_status(monument_id):
    session_id = request.cookies.get('session_id')
    if not session_id:
        return jsonify({"hasVoted": False})
    
    conn = await get_db_conn()
    try:
        vote = await conn.fetchrow(
            "SELECT vote_type FROM votes WHERE monument_id = $1 AND session_id = $2",
            monument_id, session_id
        )
        if vote:
            frontend_vote_type = 'restore' if vote['vote_type'] == 'votes_restore' else 'keep'
            return jsonify({
                "hasVoted": True,
                "voteType": frontend_vote_type
            })
        return jsonify({"hasVoted": False})
    finally:
        await conn.close()
        
@app.route('/api/propose-monument', methods=['POST'])
async def propose_monument():
    data = request.json
    try:
        conn = await get_db_conn()
        await conn.execute(
            "INSERT INTO proposed_monuments (title, latitude, longitude) VALUES ($1, $2, $3)",
            data['title'], data['latitude'], data['longitude']
        )
        
        await send_telegram_notification(
            "Новое предложение памятника",
            f"*Название:* {data['title']}",
            f"*Координаты:* {data['latitude']}, {data['longitude']}",
            "*Статус:* Требует проверки"
        )
        
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        await conn.close()

@app.route('/api/proposed-monuments', methods=['GET'])
async def get_proposed_monuments():
    conn = await get_db_conn()
    try:
        monuments = await conn.fetch("SELECT * FROM proposed_monuments")
        return jsonify([dict(m) for m in monuments])
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        await conn.close()

@app.route('/api/proposed-monuments/<int:id>', methods=['GET'])
async def get_proposed_monument(id):
    conn = await get_db_conn()
    try:
        monument = await conn.fetchrow(
            "SELECT * FROM proposed_monuments WHERE id = $1",
            id
        )
        if monument:
            return jsonify(dict(monument))
        else:
            return jsonify({"error": "Monument not found"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        await conn.close()

@app.route('/api/proposed-monuments/<int:id>', methods=['DELETE'])
async def delete_proposed_monument(id):
    conn = await get_db_conn()
    try:
        await conn.execute(
            "DELETE FROM proposed_monuments WHERE id = $1",
            id
        )
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        await conn.close()

@app.route('/api/approve-monument', methods=['POST'])
async def approve_monument():
    try:
        proposal_id = int(request.form['proposal_id'])
        title = request.form['title']
        description = request.form['description']
        city = request.form['city']
        latitude = float(request.form['latitude'])
        longitude = float(request.form['longitude'])
        status = request.form['status']
        
        image_paths = []
        for file in request.files.getlist('images'):
            if file.filename != '':
                filename = secure_filename(file.filename)
                os.makedirs(os.path.join(app.config['UPLOAD_FOLDER'], 'monuments'), exist_ok=True)
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], 'monuments', filename)
                file.save(file_path)
                image_paths.append(filename)
        
        conn = await get_db_conn()
        try:
            await conn.execute(
                "INSERT INTO monuments (title, description, city, latitude, longitude, status, images) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                title, description, city, latitude, longitude, status, image_paths
            )
            
            await conn.execute(
                "DELETE FROM proposed_monuments WHERE id = $1",
                proposal_id
            )
            
            return jsonify({"status": "success"})
        finally:
            await conn.close()
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/monuments', methods=['POST'])
async def add_monument():
    try:
        title = request.form['title']
        description = request.form['description']
        city = request.form['city']
        latitude = float(request.form['latitude'])
        longitude = float(request.form['longitude'])
        status = request.form['status']
        
        image_paths = []
        for file in request.files.getlist('images'):
            if file.filename != '':
                filename = secure_filename(file.filename)
                os.makedirs(os.path.join(app.config['UPLOAD_FOLDER'], 'monuments'), exist_ok=True)
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], 'monuments', filename)
                file.save(file_path)
                image_paths.append(filename)
        
        conn = await get_db_conn()
        try:
            await conn.execute(
                "INSERT INTO monuments (title, description, city, latitude, longitude, status, images) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                title, description, city, latitude, longitude, status, image_paths
            )
            
            return jsonify({"status": "success"})
        finally:
            await conn.close()
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/reject-monument/<int:id>', methods=['POST'])
async def reject_monument(id):
    conn = await get_db_conn()
    try:
        await conn.execute(
            "DELETE FROM proposed_monuments WHERE id = $1",
            id
        )
        return jsonify({"status": "success"})
    finally:
        await conn.close()
        
@app.route('/api/monuments/<int:id>', methods=['DELETE'])
async def delete_monument(id):
    conn = await get_db_conn()
    try:
        await conn.execute("DELETE FROM monuments WHERE id = $1", id)
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        await conn.close()

@app.route('/api/proposed-monuments/count', methods=['GET'])
async def get_proposed_monuments_count():
    conn = await get_db_conn()
    try:
        count = await conn.fetchval("SELECT COUNT(*) FROM proposed_monuments")
        return jsonify({"count": count})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        await conn.close()

@app.route('/api/proposed-monuments/<int:id>', methods=['PUT'])
async def update_proposed_monument(id):
    data = request.json
    try:
        conn = await get_db_conn()
        await conn.execute(
            "UPDATE proposed_monuments SET title = $1, latitude = $2, longitude = $3 WHERE id = $4",
            data['title'], data['latitude'], data['longitude'], id
        )
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        await conn.close()
        
@app.route('/latest-news')
def latest_news_full():
    async def _async_get_news():
        conn = await get_db_conn()
        try:
            news = await conn.fetch("SELECT * FROM news WHERE section = 'latest' ORDER BY created_at DESC")
            return render_template('latest_news.html', 
                                news=news, 
                                title="Последние новости")
        finally:
            await conn.close()
    return asyncio.run(_async_get_news())

@app.route('/restored-news')
def restored_news_full():
    async def _async_get_news():
        conn = await get_db_conn()
        try:
            news = await conn.fetch("SELECT * FROM news WHERE section = 'restored' ORDER BY created_at DESC")
            return render_template('restored_news.html', 
                                news=news, 
                                title="Отреставрированные памятники")
        finally:
            await conn.close()
    return asyncio.run(_async_get_news())

@app.route('/upcoming-news')
def upcoming_news_full():
    async def _async_get_news():
        conn = await get_db_conn()
        try:
            news = await conn.fetch("SELECT * FROM news WHERE section = 'upcoming' ORDER BY created_at DESC")
            return render_template('upcoming_news.html', 
                                news=news, 
                                title="Планируемые проекты")
        finally:
            await conn.close()
    return asyncio.run(_async_get_news())

@app.route('/check_flash_drive', methods=['GET'])
def check_flash_drive():
    if verify_flash_drive():
        return jsonify({"valid": True, "destruct_key": DESTRUCT_KEY})
    return jsonify({"valid": False}), 403

def verify_flash_drive():
    if not FLASH_DRIVE_HASH:
        return False
    
    try:
        if sys.platform == 'win32':
            output = subprocess.check_output(['wmic', 'logicaldisk', 'get', 'DeviceID,VolumeSerialNumber']).decode()
            serials = [line.split()[1] for line in output.split('\n') if line.strip() and len(line.split()) > 1]
        else:
            output = subprocess.check_output(['lsblk', '-o', 'UUID', '-n']).decode()
            serials = [line.strip() for line in output.split('\n') if line.strip()]
        
        drive_hash = hashlib.sha256(','.join(serials).encode()).hexdigest()
        return drive_hash == FLASH_DRIVE_HASH
    except Exception as e:
        return False
        

if __name__ == '__main__':
    asyncio.run(init_db())
    app.run(host='0.0.0.0', port=5000, debug=True)