# SPDX-License-Identifier: GPL-3.0-or-later

# Raye Explorer looks for Dolphin's version control library on the system.
# On Arch that library is part of the dolphin package, which raye-files takes
# the place of. So this file answers the search by building the library from
# the source Raye Explorer still carries, for the plugins of dolphin-plugins.

include(CMakeFindDependencyMacro)
find_dependency(Qt6Gui)
find_dependency(KF6KIO)

set(_vcs "${CMAKE_SOURCE_DIR}/src/views/versioncontrol")
add_library(DolphinVcs SHARED
    "${_vcs}/kversioncontrolplugin.cpp"
    "${_vcs}/kversioncontrolplugin.h"
)
generate_export_header(DolphinVcs BASE_NAME dolphinvcs)
target_include_directories(DolphinVcs PUBLIC "${CMAKE_CURRENT_BINARY_DIR}")
target_link_libraries(DolphinVcs PUBLIC Qt6::Gui KF6::KIOCore)

# The name the plugins are linked to.
set_target_properties(DolphinVcs PROPERTIES
    OUTPUT_NAME dolphinvcs
    VERSION ${RELEASE_SERVICE_VERSION}
    SOVERSION 6
)
install(TARGETS DolphinVcs LIBRARY DESTINATION ${KDE_INSTALL_LIBDIR} NAMELINK_SKIP)
