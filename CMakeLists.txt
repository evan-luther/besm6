cmake_minimum_required(VERSION 3.16)
project(besm6 VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release)
endif()

add_library(besm6 src/besm6.cpp)
add_library(besm6::besm6 ALIAS besm6)
target_compile_features(besm6 PUBLIC cxx_std_17)
target_include_directories(besm6 PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
if(NOT MSVC)
  target_compile_options(besm6 PRIVATE -Wall -Wextra)
endif()

# Only when this is the top-level project: the command line tool and the tests.
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
  add_executable(besm6_synth cli/besm6_synth.cpp)
  target_link_libraries(besm6_synth PRIVATE besm6)

  enable_testing()
  add_executable(besm6_tests tests/test_besm6.cpp)
  target_link_libraries(besm6_tests PRIVATE besm6)
  target_include_directories(besm6_tests PRIVATE src)
  add_test(NAME besm6_tests COMMAND besm6_tests)

  include(GNUInstallDirs)
  install(TARGETS besm6 besm6_synth EXPORT besm6Targets)
  install(DIRECTORY include/ DESTINATION ${CMAKE_INSTALL_INCLUDEDIR})
  install(EXPORT besm6Targets NAMESPACE besm6:: DESTINATION ${CMAKE_INSTALL_LIBDIR}/cmake/besm6 FILE besm6Config.cmake)
endif()
