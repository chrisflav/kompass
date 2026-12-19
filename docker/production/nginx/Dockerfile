FROM nginx:1.31@sha256:d7651a0bea498cc758e97b83fd83bfd43971169f4a5ef8009ccda1cec48813e7

COPY nginx.conf /etc/nginx/nginx.conf
COPY kompass.nginx.conf /etc/nginx/sites-available/kompass.nginx.conf
RUN mkdir /etc/nginx/sites-enabled
RUN ln -s /etc/nginx/sites-available/kompass.nginx.conf /etc/nginx/sites-enabled/

CMD ["nginx", "-g", "daemon off;"]
