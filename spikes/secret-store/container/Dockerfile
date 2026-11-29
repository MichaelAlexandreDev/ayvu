# Disposable keyring for #160 research: GNOME Keyring on a private session bus, never the user's.
# Built with network access for packages; every run uses --network none (see states.sh).
ARG BASE
FROM ${BASE}
RUN pacman -Sy --noconfirm --needed gnome-keyring dbus python uv >/dev/null \
    && pacman -Scc --noconfirm >/dev/null
RUN useradd --create-home research
USER research
WORKDIR /home/research
# The locked research set, the same one the host proof used.
COPY --chown=research pyproject.toml uv.lock /home/research/manifest/
RUN UV_PROJECT_ENVIRONMENT=/home/research/venv UV_PYTHON_DOWNLOADS=never \
    uv sync --project /home/research/manifest --locked --no-build -q
COPY --chown=research probe.py /home/research/spike/probe.py
COPY --chown=research container/operator.py container/session.sh container/inside.sh /home/research/spike/container/
