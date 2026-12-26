// SPDX-License-Identifier: GPL-3.0-or-later
// Update history: what pacman's log says about updates.
//   test-update-history            the checks
//   test-update-history <log>      what a log gives, to look at
#include "pacmanlog.h"

#include <QFile>
#include <QTextStream>
#include <QTimeZone>

#include <cstdio>

static int failed = 0;

static void check(bool ok, const char *what)
{
    if (!ok) {
        std::fprintf(stderr, "FAILED: %s\n", what);
        ++failed;
    }
}

static QVariantMap package(const QVariantList &history, int entry, int at)
{
    return history.value(entry).toMap().value(QStringLiteral("packages")).toList().value(at).toMap();
}

int main(int argc, char **argv)
{
    if (argc == 2) {
        QFile f(QString::fromLocal8Bit(argv[1]));
        if (!f.open(QIODevice::ReadOnly))
            return 1;
        QTextStream out(stdout);
        const QVariantList history = PacmanLog::history(f.readAll());
        for (const QVariant &e : history) {
            const QVariantList packages = e.toMap().value(QStringLiteral("packages")).toList();
            out << QDateTime::fromSecsSinceEpoch(e.toMap().value(QStringLiteral("time")).toLongLong()).toString(Qt::ISODate);
            for (const QVariant &p : packages)
                out << ' ' << p.toMap().value(QStringLiteral("name")).toString() << '/' << p.toMap().value(QStringLiteral("kind")).toString();
            out << '\n';
        }
        return 0;
    }

    const QByteArray log =
        "[2026-10-01T07:00:00+0100] [ALPM] upgraded half (1-1 -> 2-1)\n"
        "[2026-10-31T07:00:01+0100] [PACMAN] Running 'pacman -Su'\n"
        "[2026-10-31T07:00:03+0100] [ALPM] transaction started\n"
        "[2026-10-31T07:00:04+0100] [ALPM] upgraded firefox (140.0-1 -> 1:141.0-1)\n"
        "[2026-10-31T07:00:05+0100] [ALPM] upgraded linux-raye (7.2.9-1 -> 7.3.1-1)\n"
        "[2026-10-31T07:00:06+0100] [ALPM] upgraded linux-raye-nvidia-open (1-1 -> 1-2)\n"
        "[2026-10-31T07:00:06+0100] [ALPM] installed newcomer (1-1)\n"
        "[2026-10-31T07:01:40+0100] [ALPM] transaction completed\n"
        "[2026-10-31T07:01:41+0100] [ALPM] running '90-mkinitcpio-install.hook'...\n"
        "[2026-11-01T06:00:00+0100] [ALPM] transaction started\n"
        "[2026-11-01T06:00:00+0100] [ALPM] installed game (1-1)\n"
        "[2026-11-01T06:00:01+0100] [ALPM] transaction completed\n"
        "[2026-11-01T07:00:00+0100] [ALPM] transaction started\n"
        "[2026-11-01T07:00:01+0100] [ALPM] upgraded openssl (3.5.1-1 -> 3.5.1-2)\n";
    const QVariantList history = PacmanLog::history(log);
    check(history.size() == 2, "two updates, without the half one and the program put in by hand");
    check(package(history, 0, 0).value(QStringLiteral("name")) == QStringLiteral("openssl"), "newest first");
    check(history.value(1).toMap().value(QStringLiteral("time")).toLongLong()
              == QDateTime(QDate(2026, 10, 31), QTime(6, 0, 3), QTimeZone::UTC).toSecsSinceEpoch(), "the time and its zone");
    check(history.value(1).toMap().value(QStringLiteral("packages")).toList().size() == 3, "three packages");
    check(package(history, 1, 0).value(QStringLiteral("from")) == QStringLiteral("140.0-1"), "the version before");
    check(package(history, 1, 0).value(QStringLiteral("to")) == QStringLiteral("1:141.0-1"), "the version after");
    check(package(history, 1, 0).value(QStringLiteral("kind")) == QStringLiteral("system"), "a program");
    check(package(history, 1, 1).value(QStringLiteral("kind")) == QStringLiteral("kernel"), "a kernel");
    check(package(history, 1, 2).value(QStringLiteral("kind")) == QStringLiteral("driver"), "a driver");
    check(PacmanLog::history(log, 1).size() == 1, "no more than asked for");
    check(PacmanLog::history(QByteArray()).isEmpty(), "an empty log");
    for (const char *driver : {"nvidia-utils", "lib32-nvidia-utils", "raye-nvidia", "amd-ucode", "linux-firmware-intel"})
        check(PacmanLog::kindOf(QString::fromLatin1(driver)) == QStringLiteral("driver"), driver);
    for (const char *kernel : {"linux", "linux-raye", "linux-raye-headers", "linux-lts"})
        check(PacmanLog::kindOf(QString::fromLatin1(kernel)) == QStringLiteral("kernel"), kernel);
    if (!failed)
        std::puts("update history: ok");
    return failed ? 1 : 0;
}
