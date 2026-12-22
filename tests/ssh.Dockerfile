FROM docker.io/library/debian@sha256:2638034768f4c5177f39080812627b6f5018be2fd57f07d2515052463eea0466
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends git python3 util-linux openssh-server openssh-client libsqlite3-0 \
    && rm -rf /var/lib/apt/lists/* /etc/ssh/ssh_host_* \
    && useradd --create-home --home-dir /tmp/cinch-ssh-home.test -p '*' --shell /bin/sh cinchtest
USER cinchtest
WORKDIR /tmp/cinch-ssh-home.test
CMD ["sh","-ec","umask 077; tar xf -; exec ssh-agent python3 comparison/ssh_loopback.py /tmp/cinch-ssh-home.test /usr/sbin/sshd"]
