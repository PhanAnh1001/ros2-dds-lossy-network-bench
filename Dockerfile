# Image ddsbench-ros2:week1 - ROS 2 Jazzy with Fast DDS (default), Cyclone DDS and Zenoh RMW.
FROM ros:jazzy-ros-base
RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-jazzy-rmw-cyclonedds-cpp ros-jazzy-rmw-zenoh-cpp ros-jazzy-rmw-fastrtps-cpp \
      iproute2 iputils-ping \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /work
