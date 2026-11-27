# Public :443 is nginx's stream block in nginx.conf, which sends
# salestracker.metaboxsoft.com (and the old track.peoplehr.cloud, kept for
# phones that still have it) here by SNI, and every other site to Apache. Port 80 and
# certificate renewal stay on Apache. Because of that stream hop every client
# appears as 127.0.0.1 here, so per-IP limits can't be used in this file.

server {
    listen 127.0.0.1:8543 ssl;
    server_name salestracker.metaboxsoft.com track.peoplehr.cloud;

    ssl_certificate /etc/letsencrypt/live/salestracker.metaboxsoft.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/salestracker.metaboxsoft.com/privkey.pem;

    # Browsers always use HTTPS for this address (30 days). Not for other
    # subdomains, because other sites share these domains.
    add_header Strict-Transport-Security "max-age=2592000" always;

    # Visit photos are larger than nginx's 1 MB default.
    client_max_body_size 15m;

    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto https;

    location /ws/ {
        # The sign-in token travels in this address, so it isn't logged.
        access_log off;
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 3600s;
    }

    location /static/ {
        alias /var/www/peopletrack/backend/staticfiles/;
        expires 7d;
    }

    location /media/ {
        alias /var/www/peopletrack/backend/media/;
        expires 7d;
        # Uploaded files are only ever shown as pictures, never run as pages.
        add_header Strict-Transport-Security "max-age=2592000" always;
        add_header X-Content-Type-Options nosniff always;
        add_header Content-Security-Policy "default-src 'none'; img-src 'self'; sandbox" always;
    }

    # The API's documentation stays off the public internet.
    location /api/docs/ {
        return 404;
    }

    location /api/schema/ {
        return 404;
    }

    location /api/v1/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_read_timeout 90s;
    }

    location /admin/ {
        proxy_pass http://127.0.0.1:8000;
    }

    # Everything else is the web panel, including its /api/session routes.
    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_http_version 1.1;
    }
}
